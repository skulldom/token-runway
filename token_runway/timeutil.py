"""时间解析：接口里的时间可能是 ISO 字符串、秒、毫秒，或一段倒计时。"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

_MIN_EPOCH = 1_000_000_000  # 2001 年；比它小的数字不当成时间戳
_NUMERIC = re.compile(r"-?\d+(?:\.\d+)?")

_LOOSE_DATE = re.compile(
    r"^(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})\s*日?"
    r"(?:\s+(\d{1,2}):(\d{2})(?::(\d{2}))?)?$"
)
_DURATION_PART = re.compile(
    r"(\d+(?:\.\d+)?)\s*(小时|分钟|天|日|时|分|秒|days?|hours?|mins?|min|sec|s|d|h|m)",
    re.IGNORECASE,
)
_UNIT_SECONDS = {
    "天": 86400, "日": 86400, "d": 86400, "day": 86400, "days": 86400,
    "小时": 3600, "时": 3600, "h": 3600, "hour": 3600, "hours": 3600,
    "分钟": 60, "分": 60, "m": 60, "min": 60, "mins": 60,
    "秒": 1, "s": 1, "sec": 1,
}


def now_local() -> datetime:
    """当前时间，带本机时区。"""
    return datetime.now().astimezone()


def to_utc_iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def from_utc_iso(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone()


def _from_epoch(number: float) -> datetime | None:
    if number < _MIN_EPOCH:
        return None
    if number >= 1e15:
        number /= 1e6  # 微秒
    elif number >= 1e12:
        number /= 1e3  # 毫秒
    return datetime.fromtimestamp(number, tz=timezone.utc).astimezone()


def parse_datetime(value: object) -> datetime | None:
    """把常见写法解析成带时区的本地时间；看不懂返回 None。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return _from_epoch(float(value))
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if _NUMERIC.fullmatch(text):  # 纯数字：当成时间戳（秒、毫秒或微秒）
        return _from_epoch(float(text))
    if text[-1] in "Zz":
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        matched = _LOOSE_DATE.match(text)
        if matched is None:
            return None
        year, month, day, hour, minute, second = (int(part or 0) for part in matched.groups())
        parsed = datetime(year, month, day, hour, minute, second)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=now_local().tzinfo)
    return parsed.astimezone()


def parse_duration_seconds(value: object) -> float | None:
    """把「3 天 4 小时」这类倒计时文字解析成秒；没有数字单位返回 None。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if value >= 0 else None
    if not isinstance(value, str):
        return None
    total = 0.0
    found = False
    for number, unit in _DURATION_PART.findall(value):
        total += float(number) * _UNIT_SECONDS[unit.lower()]
        found = True
    return total if found else None


def countdown_text(seconds: float | None) -> str:
    """倒计时的人话写法：X 天 Y 小时 / Y 小时 Z 分 / Z 分钟。"""
    if seconds is None:
        return ""
    seconds = max(0.0, seconds)
    if seconds >= 86400:
        return f"{int(seconds // 86400)} 天 {int(seconds % 86400 // 3600)} 小时"
    if seconds >= 3600:
        return f"{int(seconds // 3600)} 小时 {int(seconds % 3600 // 60)} 分"
    return f"{int(seconds // 60)} 分钟"


def days_until(target: datetime | None, now: datetime) -> float | None:
    if target is None:
        return None
    return (target - now).total_seconds() / 86400.0


def add_seconds(now: datetime, seconds: float) -> datetime:
    return now + timedelta(seconds=seconds)
