"""从网页登录后请求到的 JSON 里找余额、已用、总量、到期和重置时间。

规则：
- 键名带「余额/剩余/可用」的数字是剩余；
- 同一个对象里同时有「已用」和「总量」，剩余 = 总量 - 已用；
- 周额度钱包只认路径或键名带「周」的；带「预充值/月/每分钟/账单/限速」的一律不要；
- 找出几个互相矛盾的剩余值时不算数，返回 None，交给页面文字或写明没找到。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from .timeutil import now_local, parse_datetime
from .web_words import (
    COUNTDOWN_WORDS, EXPIRE_WORDS, REMAIN_WORDS, RESET_WORDS, TOTAL_WORDS,
    UNIT_KEYS, USED_WORDS, WEEK_WORDS, as_amount, has, normalize_unit, rejected, tokens, unit_from_tokens,
)


@dataclass
class Reading:
    remaining: float
    used: float | None = None
    total: float | None = None
    unit: str | None = None
    expires_at: datetime | None = None
    reset_at: datetime | None = None
    score: int = 0
    path: str = ""


def _first_time(fields: list[tuple[str, list[str], object]], words: tuple[str, ...], now: datetime) -> datetime | None:
    """找第一个时间：ISO 字符串、时间戳都认；键名带「in/秒」的当倒计时秒数。"""
    for _key, key_words, value in fields:
        if not has(key_words, words) or rejected(key_words):
            continue
        moment = parse_datetime(value)
        if moment is not None:
            return moment
        if has(key_words, COUNTDOWN_WORDS):
            seconds = as_amount(value)
            if seconds is not None and 0 <= seconds < 1e7:
                return now + timedelta(seconds=seconds)
    return None


def _amount_field(
    fields: list[tuple[str, list[str], object]], words: tuple[str, ...]
) -> tuple[float, list[str]] | None:
    for _key, key_words, value in fields:
        if has(key_words, words) and not rejected(key_words):
            amount = as_amount(value)
            if amount is not None:
                return amount, key_words
    return None


def _node_readings(
    node: dict[str, Any], path_words: list[str], path_text: str, weekly: bool, now: datetime
) -> list[Reading]:
    if rejected(path_words):
        return []
    fields = [(str(k), tokens(k), v) for k, v in node.items() if not isinstance(v, (dict, list))]
    unit = next((normalize_unit(v) for k, _w, v in fields if k.lower() in UNIT_KEYS), None)
    expires_at = _first_time(fields, EXPIRE_WORDS, now)
    reset_at = _first_time(fields, RESET_WORDS, now)
    bonus = (1 if unit else 0) + (1 if expires_at or reset_at else 0)
    used = _amount_field(fields, USED_WORDS)
    total = _amount_field(fields, TOTAL_WORDS)
    found: list[Reading] = []
    for key, words, value in fields:
        if not has(words, REMAIN_WORDS) or rejected(words):
            continue
        amount = as_amount(value)
        if amount is None or (weekly and not has(path_words + words, WEEK_WORDS)):
            continue
        found.append(Reading(
            remaining=amount, used=used[0] if used else None, total=total[0] if total else None,
            unit=unit or unit_from_tokens(words), expires_at=expires_at, reset_at=reset_at,
            score=3 + bonus, path=f"{path_text}.{key}",
        ))
    if used and total and total[0] >= used[0]:
        if not weekly or has(path_words + used[1] + total[1], WEEK_WORDS):
            found.append(Reading(
                remaining=total[0] - used[0], used=used[0], total=total[0], unit=unit,
                expires_at=expires_at, reset_at=reset_at, score=2 + bonus, path=f"{path_text}[已用/总量]",
            ))
    return found


def _walk(node: object, path_words: list[str], path_text: str, weekly: bool, now: datetime, out: list[Reading]) -> None:
    if isinstance(node, list):
        for index, child in enumerate(node):
            _walk(child, path_words, f"{path_text}[{index}]", weekly, now, out)
        return
    if not isinstance(node, dict):
        return
    out.extend(_node_readings(node, path_words, path_text, weekly, now))
    for key, value in node.items():
        if isinstance(value, (dict, list)):
            _walk(value, path_words + tokens(key), f"{path_text}.{key}", weekly, now, out)


def _pick(readings: list[Reading]) -> Reading | None:
    """取分数最高的一组；这一组里数值互相矛盾就不算数。"""
    if not readings:
        return None
    best = max(r.score for r in readings)
    top = [r for r in readings if r.score == best]
    if len({round(r.remaining, 9) for r in top}) > 1:
        return None
    return top[0]


def extract_from_json(payload: object, weekly: bool = False, now: datetime | None = None) -> Reading | None:
    """从一份 JSON 里找余额。找不到或拿不准返回 None。"""
    found: list[Reading] = []
    _walk(payload, [], "", weekly, now or now_local(), found)
    return _pick(found)


def extract_from_payloads(
    payloads: list[tuple[str, object]], weekly: bool = False, now: datetime | None = None
) -> Reading | None:
    """从页面请求到的多份 JSON 里找余额（url, 内容）。"""
    readings = [r for _url, payload in payloads if (r := extract_from_json(payload, weekly, now)) is not None]
    return _pick(readings)


def resolve_path(payload: object, path: str) -> object | None:
    """按 a.b.0.c 这样的点号路径取值；中途走不通返回 None。"""
    node = payload
    for part in path.split("."):
        if isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        elif isinstance(node, dict) and part in node:
            node = node[part]
        else:
            return None
    return node


def extract_by_paths(payload: object, paths: dict[str, str], now: datetime | None = None) -> Reading | None:
    """按配置里写死的字段路径取值：remaining / used / total / unit / expires_at / reset_at。"""
    values = {name: resolve_path(payload, path) for name, path in paths.items() if path}
    used, total = as_amount(values.get("used")), as_amount(values.get("total"))
    remaining = as_amount(values.get("remaining"))
    if remaining is None and used is not None and total is not None:
        remaining = total - used
    if remaining is None:
        return None
    return Reading(
        remaining=remaining, used=used, total=total, unit=normalize_unit(values.get("unit")),
        expires_at=parse_datetime(values.get("expires_at")), reset_at=parse_datetime(values.get("reset_at")),
        score=99, path="json_paths",
    )
