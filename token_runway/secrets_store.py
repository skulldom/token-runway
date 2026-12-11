"""账密、登录态、用量台地址的加密存取。

文件落在用户目录的 user-data/secrets.dpapi，用 DPAPI 加密，仓库里没有密钥。
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

from . import dpapi, paths
from .app_logging import get_logger

LOG = get_logger("secrets")
MAGIC = b"TRUNWAY1"  # 文件头，只用来认文件；后面跟的是 DPAPI 密文
VERSION = 1


class SecretsError(RuntimeError):
    """加密文件读写失败。"""


def _empty() -> dict[str, Any]:
    return {"version": VERSION, "usage_desk_base_url": "", "credentials": {}, "sessions": {}}


class SecretsStore:
    def __init__(self, path: Path | None = None) -> None:
        self._path = path or paths.secrets_file()
        self._lock = threading.RLock()
        self._cache: dict[str, Any] | None = None

    def _load(self) -> dict[str, Any]:
        if self._cache is not None:
            return self._cache
        if not self._path.exists():
            self._cache = _empty()
            return self._cache
        try:
            raw = self._path.read_bytes()
            if not raw.startswith(MAGIC):
                raise SecretsError("不是本程序的加密文件")
            data = json.loads(dpapi.unprotect(raw[len(MAGIC):]).decode("utf-8"))
            if not isinstance(data, dict):
                raise SecretsError("加密文件内容不是对象")
        except (OSError, dpapi.DpapiError, ValueError) as exc:
            raise SecretsError(f"读不了加密文件 {self._path}：{exc}") from exc
        merged = _empty()
        merged.update(data)
        self._cache = merged
        return merged

    def _save(self, data: dict[str, Any]) -> None:
        blob = MAGIC + dpapi.protect(json.dumps(data, ensure_ascii=False).encode("utf-8"))
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temp = self._path.with_name(self._path.name + ".tmp")
        temp.write_bytes(blob)
        os.replace(temp, self._path)  # 写到一半断电也不会留下半个文件
        self._cache = data

    def usage_desk_url(self) -> str:
        with self._lock:
            return str(self._load().get("usage_desk_base_url") or "")

    def set_usage_desk_url(self, url: str) -> None:
        with self._lock:
            data = dict(self._load())
            data["usage_desk_base_url"] = url.strip()
            self._save(data)

    def credentials(self, wallet_id: str) -> dict[str, str] | None:
        """返回 {username, password}；没填过返回 None。"""
        with self._lock:
            found = self._load()["credentials"].get(wallet_id)
            return dict(found) if isinstance(found, dict) else None

    def set_credentials(self, wallet_id: str, username: str, password: str) -> None:
        with self._lock:
            data = dict(self._load())
            data["credentials"] = dict(data["credentials"])
            data["credentials"][wallet_id] = {"username": username, "password": password}
            self._save(data)
            LOG.info("已保存 %s 的账号（已加密）", wallet_id)

    def session(self, wallet_id: str) -> dict[str, Any] | None:
        """返回登录态（Cookie 和本地存储）；没登录过返回 None。"""
        with self._lock:
            found = self._load()["sessions"].get(wallet_id)
            return dict(found) if isinstance(found, dict) else None

    def set_session(self, wallet_id: str, state: dict[str, Any]) -> None:
        with self._lock:
            data = dict(self._load())
            data["sessions"] = dict(data["sessions"])
            data["sessions"][wallet_id] = state
            self._save(data)

    def forget(self, wallet_id: str) -> None:
        """删掉这个钱包的账密和登录态。"""
        with self._lock:
            data = dict(self._load())
            data["credentials"] = {k: v for k, v in data["credentials"].items() if k != wallet_id}
            data["sessions"] = {k: v for k, v in data["sessions"].items() if k != wallet_id}
            self._save(data)
            LOG.info("已清除 %s 的账密和登录态", wallet_id)
