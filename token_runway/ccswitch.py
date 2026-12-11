"""从本机 CC Switch 的数据库里读出各家的接口地址和密钥，用来向各家查询模型名单。

只读 CC Switch 的数据库。密钥只在内存里用一下：不写日志，也不存进看板自己的任何文件。
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .app_logging import get_logger

LOG = get_logger("ccswitch")

# 字段名里有这些词的是接口地址 / 密钥
URL_WORDS = ("base_url", "baseurl")
KEY_WORDS = ("key", "token", "secret")
MIN_KEY_LENGTH = 12  # 比这短的多半是数字设置（比如输出长度），不是密钥
# Grok Build、Codex 这类配置是一段文本：base_url="…"、api_key="…"
_TEXT_PAIR = re.compile(r'^\s*(base_url|api_key)\s*=\s*"([^"]+)"', re.MULTILINE)


@dataclass
class ApiSource:
    """CC Switch 里的一条配置：哪个网站、接口地址、密钥。"""

    name: str
    host: str        # 接口的域名
    base_url: str
    api_key: str     # 只在内存里


def default_db_path() -> Path:
    return Path(os.environ.get("USERPROFILE") or Path.home()) / ".cc-switch" / "cc-switch.db"


def _from_text(text: str) -> tuple[str | None, str | None]:
    pairs = dict(_TEXT_PAIR.findall(text))
    return pairs.get("base_url"), pairs.get("api_key")


def _find(node: Any) -> tuple[str | None, str | None]:
    """在嵌套的配置里找（接口地址, 密钥）。"""
    base: str | None = None
    key: str | None = None
    if isinstance(node, dict):
        for name, value in node.items():
            if isinstance(value, str):
                lowered = name.lower()
                if base is None and any(w in lowered for w in URL_WORDS) and value.startswith("http"):
                    base = value
                elif key is None and any(w in lowered for w in KEY_WORDS) and len(value) >= MIN_KEY_LENGTH:
                    key = value
                elif "\n" in value and "=" in value:  # 一段配置文本
                    text_base, text_key = _from_text(value)
                    base, key = base or text_base, key or text_key
            elif isinstance(value, (dict, list)):
                found_base, found_key = _find(value)
                base, key = base or found_base, key or found_key
    elif isinstance(node, list):
        for item in node:
            found_base, found_key = _find(item)
            base, key = base or found_base, key or found_key
    return base, key


def load_sources(db_path: Path | None = None) -> list[ApiSource]:
    """CC Switch 里所有带接口地址和密钥的配置。数据库不存在或读不了时返回空列表。"""
    path = db_path or default_db_path()
    if not path.exists():
        return []
    try:
        connection = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        try:
            rows = connection.execute("SELECT name, settings_config FROM providers").fetchall()
        finally:
            connection.close()
    except sqlite3.Error as exc:
        LOG.warning("读不了 CC Switch 的数据库（%s）", exc.__class__.__name__)
        return []
    sources: list[ApiSource] = []
    for name, raw in rows:
        try:
            config = json.loads(raw or "{}")
        except ValueError:
            continue
        base, key = _find(config)
        host = urlsplit(base or "").netloc.lower()
        if base and key and host:
            sources.append(ApiSource(str(name), host, base.rstrip("/"), key))
    return sources


def find_source(host_part: str, db_path: Path | None = None) -> ApiSource | None:
    """找接口域名里包含 host_part 的第一条配置（比如 api_host 写 b.ai，能对上 api.b.ai）。"""
    return next((source for source in load_sources(db_path) if host_part.lower() in source.host), None)
