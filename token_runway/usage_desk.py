"""公司用量台：读 /api/snapshots，把四家 Coding Plan 的窗口归一成统一结构。

接口的具体字段名以本机真实返回为准；这里对常见写法都做了兼容，
遇到看不懂的格式会抛 UsageDeskError，由界面写明「格式看不懂」。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import requests

from .app_logging import get_logger
from .model_extract import extract_models
from .timeutil import now_local
from .usage_fields import as_text, first_value
from .usage_windows import UsageWindow, parse_windows

LOG = get_logger("usage_desk")

# 已知四家：键、中文名、识别关键词（英文按整词匹配，中文按包含匹配）
KNOWN_PROVIDERS: list[tuple[str, str, tuple[str, ...]]] = [
    ("minimax", "MiniMax Coding Plan", (r"minimax",)),
    ("zhipu", "智谱 GLM Coding Plan", (r"zhipu", r"glm", r"智谱")),
    ("volc", "火山方舟 Coding Plan", (r"volc\w*", r"ark", r"火山", r"方舟")),
    ("ant", "蚂蚁数科 Coding Plan", (r"ant\w*", r"蚂蚁")),
]
PROVIDER_LIST_KEYS = ("snapshots", "data", "items", "providers", "results", "list")
PROVIDER_ID_KEYS = ("provider", "provider_id", "id", "key", "slug")
PROVIDER_NAME_KEYS = ("name", "display_name", "title", "provider_name", "label", "provider", "id", "key", "slug")
DATA_KEYS = ("data", "usage", "snapshot")  # 这家的数据可能包在这样的字段里
ERROR_KEYS = ("error", "err", "error_message")
MESSAGE_KEYS = ("message", "detail", "reason")
FAILED_STATUS = {"error", "failed", "fail", "invalid", "failure"}


class UsageDeskError(RuntimeError):
    """用量台连不上，或返回的格式看不懂。"""


@dataclass
class UsageProvider:
    key: str
    name: str
    ok: bool = True
    error: str | None = None
    windows: list[UsageWindow] = field(default_factory=list)
    models: list[str] = field(default_factory=list)  # 快照里带了模型名单时有内容


def _known_key(text: str) -> str | None:
    lowered = text.lower()
    for key, _name, words in KNOWN_PROVIDERS:
        for word in words:
            pattern = rf"(?<![a-z]){word}(?![a-z])" if word.isascii() else word
            if re.search(pattern, lowered):
                return key
    return None


def _provider_items(payload: object) -> list[tuple[str | None, object]] | None:
    if isinstance(payload, list):
        return [(None, item) for item in payload]
    if not isinstance(payload, dict):
        return None
    for key in PROVIDER_LIST_KEYS:
        value = payload.get(key)
        if isinstance(value, list):
            return [(None, item) for item in value]
        if isinstance(value, dict):
            return list(value.items())
    if payload and all(isinstance(value, (dict, list)) for value in payload.values()):
        return list(payload.items())
    return None


def _error_text(item: dict[str, Any]) -> str | None:
    failed = item.get("ok") is False or item.get("success") is False
    if str(item.get("status") or "").lower() in FAILED_STATUS:
        failed = True
    direct = as_text(first_value(item, ERROR_KEYS))
    if direct:
        return direct
    if failed:
        return as_text(first_value(item, MESSAGE_KEYS)) or "用量台报告这一家失败"
    return None


def _content_of(item: dict[str, Any]) -> dict[str, Any]:
    """这一家里放实际内容的那一层：有 data 这样的字段时，把它和外层合在一起看。"""
    for key in DATA_KEYS:
        inner = item.get(key)
        if isinstance(inner, dict):
            return {**item, **inner}
    return item


def parse_snapshots(payload: object, now: datetime | None = None) -> list[UsageProvider]:
    """把 /api/snapshots 的返回归一成 UsageProvider 列表。"""
    now = now or now_local()
    items = _provider_items(payload)
    if items is None:
        raise UsageDeskError("用量台返回的格式看不懂")
    merged: dict[str, UsageProvider] = {}
    for key, item in items:
        if not isinstance(item, dict):
            continue
        raw_id = as_text(first_value(item, PROVIDER_ID_KEYS)) or (str(key) if key else "")
        raw_name = as_text(first_value(item, PROVIDER_NAME_KEYS)) or raw_id or "未知"
        known = _known_key(raw_id) or _known_key(raw_name)
        title = next((n for k, n, _w in KNOWN_PROVIDERS if k == known), raw_name)
        provider = UsageProvider(key=known or raw_id or raw_name, name=title)
        error = _error_text(item)
        if error:
            provider.ok = False
            provider.error = error
        else:
            content = _content_of(item)  # 时间窗口和模型名单可能包在 data 这一层里面
            provider.windows = parse_windows(content, now)
            provider.models = extract_models(content)
        existing = merged.get(provider.key)
        if existing is None:
            merged[provider.key] = provider
        elif not provider.ok:
            existing.ok, existing.error = False, provider.error
        elif existing.ok:
            existing.windows.extend(provider.windows)  # 同一家的多个窗口分几行返回时，合并到一起
    providers = list(merged.values())
    order = {key: index for index, (key, _n, _w) in enumerate(KNOWN_PROVIDERS)}
    providers.sort(key=lambda p: (order.get(p.key, len(order)), p.name))
    return providers


DESK_TIMEOUT = 60.0  # 用量台要现查四家才返回，实测十几秒


def fetch_snapshots(base_url: str, timeout: float = DESK_TIMEOUT) -> list[UsageProvider]:
    """请求用量台。报错信息里不带内网地址。"""
    url = base_url.rstrip("/") + "/api/snapshots"
    session = requests.Session()
    session.trust_env = False  # 内网地址不走代理
    try:
        response = session.get(url, timeout=timeout, headers={"Accept": "application/json"})
    except requests.RequestException as exc:
        raise UsageDeskError(f"连不上用量台（{exc.__class__.__name__}）") from None
    finally:
        session.close()
    if response.status_code != 200:
        raise UsageDeskError(f"用量台返回 HTTP {response.status_code}")
    try:
        payload = response.json()
    except ValueError:
        raise UsageDeskError("用量台返回的不是 JSON") from None
    return parse_snapshots(payload)
