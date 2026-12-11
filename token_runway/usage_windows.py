"""用量台窗口的解析：一个窗口 = 这段已用、总量、剩余比例、下次重置。

字段名以本机真实返回为准，这里对常见写法都做了兼容。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from .timeutil import parse_datetime, parse_duration_seconds
from .usage_fields import as_number, as_ratio, as_text, first_value, has_any

WINDOW_LIST_KEYS = ("windows", "limits", "quotas", "periods", "buckets", "items", "details")
WINDOW_LABEL_KEYS = ("label", "window", "period", "name", "title", "type", "interval", "key")
USED_KEYS = ("used", "used_count", "consumed", "usage", "used_amount", "used_value")
TOTAL_KEYS = ("total", "limit", "quota", "cap", "total_count", "total_amount", "total_value")
RATIO_KEYS = (
    "remaining_ratio", "remain_ratio", "remaining_rate", "left_ratio", "remaining_percent",
    "remaining_pct", "percent_remaining", "remain_percent", "remaining_percentage", "ratio_remaining",
)
RESET_AT_KEYS = ("reset_at", "next_reset", "next_reset_at", "reset_time", "resets_at", "refresh_at", "reset_date")
RESET_IN_KEYS = (
    "reset_in", "reset_in_sec", "reset_in_secs", "reset_in_seconds", "reset_seconds", "reset_after",
    "seconds_until_reset", "reset_countdown",
)
UNIT_KEYS = ("unit", "unit_name", "currency")


@dataclass
class UsageWindow:
    label: str
    used: float | None = None
    total: float | None = None
    remaining_ratio: float | None = None  # 0~1
    reset_at: datetime | None = None
    unit: str | None = None


def _looks_like_window(raw: dict[str, Any]) -> bool:
    return has_any(raw, USED_KEYS + TOTAL_KEYS + RATIO_KEYS + RESET_AT_KEYS + RESET_IN_KEYS)


def parse_window(raw: dict[str, Any], now: datetime, label: str | None = None) -> UsageWindow:
    """把一个字典解析成窗口。label 传了就用传的（外层键名）。"""
    used = as_number(first_value(raw, USED_KEYS))
    total = as_number(first_value(raw, TOTAL_KEYS))
    ratio = as_ratio(first_value(raw, RATIO_KEYS))
    reset_at = parse_datetime(first_value(raw, RESET_AT_KEYS))
    if reset_at is None:
        seconds = parse_duration_seconds(first_value(raw, RESET_IN_KEYS))
        if seconds is not None:
            reset_at = now + timedelta(seconds=seconds)
    if ratio is None and used is not None and total and total > 0:
        ratio = max(0.0, min(1.0, (total - used) / total))
    elif ratio is not None and used is not None and total and abs(total - used - ratio * total) > 0.03 * total:
        used = total = None  # 「已用 / 总量」和剩余比例对不上：那两个数不是额度（比如是请求次数），不显示
    return UsageWindow(
        label=label or as_text(first_value(raw, WINDOW_LABEL_KEYS)) or "窗口",
        used=used,
        total=total,
        remaining_ratio=ratio,
        reset_at=reset_at,
        unit=as_text(first_value(raw, UNIT_KEYS)),
    )


def parse_windows(item: dict[str, Any], now: datetime) -> list[UsageWindow]:
    """从一家供应商的字典里找出它的窗口列表；它自己就是一个窗口时也认。"""
    for key in WINDOW_LIST_KEYS:
        value = item.get(key)
        if isinstance(value, list):
            return [parse_window(w, now) for w in value if isinstance(w, dict) and _looks_like_window(w)]
        if isinstance(value, dict):
            return [parse_window(w, now, label=str(name)) for name, w in value.items() if isinstance(w, dict)]
    return [parse_window(item, now)] if _looks_like_window(item) else []
