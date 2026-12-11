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
    COUNTDOWN_WORDS, EXPIRE_WORDS, REMAIN_WORDS, RESET_WORDS, SPECIFIC_REMAIN_WORDS, TOTAL_WORDS,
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
    fields: list[tuple[str, list[str], object]], words: tuple[str, ...], positive: bool = False
) -> tuple[float, list[str]] | None:
    """这个对象里第一个叫这个名字的数字。positive=True 时 0 和负数不要（总量是 0 没有意义）。"""
    for _key, key_words, value in fields:
        if has(key_words, words) and not rejected(key_words):
            amount = as_amount(value)
            if amount is not None and not (positive and amount <= 0):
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
    total = _amount_field(fields, TOTAL_WORDS, positive=True)
    found: list[Reading] = []
    for key, words, value in fields:
        if not has(words, REMAIN_WORDS) or rejected(words):
            continue
        amount = as_amount(value)
        if amount is None or (weekly and not has(path_words + words, WEEK_WORDS)):
            continue
        # 字段名里写明「当前 / 剩余 / 可用」的更可信：有的接口里 balance 是总额，current_balance 才是余额
        specific = 2 if has(words, SPECIFIC_REMAIN_WORDS) else 0
        whole = total
        if specific:  # 同一个对象里另有叫 balance 的数字，并且正好等于余额 + 已用：它是总额
            plain = _amount_field([(k, w, v) for k, w, v in fields if w == ["balance"]], REMAIN_WORDS)
            if plain and used and abs(plain[0] - amount - used[0]) < 0.01:
                whole = plain
        found.append(Reading(
            remaining=amount, used=used[0] if used else None, total=whole[0] if whole else None,
            unit=unit or unit_from_tokens(words), expires_at=expires_at, reset_at=reset_at,
            score=3 + specific + bonus, path=f"{path_text}.{key}",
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
    special = [reading for reading in (extract_newapi(payloads), extract_credit_plan(payloads, now),
                                       extract_resource_quota(payloads)) if reading is not None]
    return _pick(readings + special)


def _number_named(node: object, name: str) -> float | None:
    """整份数据里第一个叫这个名字的数字。"""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == name and isinstance(value, (int, float)) and not isinstance(value, bool):
                return float(value)
        for value in node.values():
            found = _number_named(value, name)
            if found is not None:
                return found
    elif isinstance(node, list):
        for item in node:
            found = _number_named(item, name)
            if found is not None:
                return found
    return None


def extract_resource_quota(payloads: list[tuple[str, object]]) -> "Reading | None":
    """资源列表式的站点（天翼云）：一个列表里每一项是一种资源的剩余和总量，带单位。

    同一项里既有免费档又有已购档时取已购档：免费额度很小，很快用完，不能代表实际还能用多少。
    """
    best: Reading | None = None
    for _url, payload in payloads:
        for item in _quota_items(payload):
            remaining, total = as_amount(item.get("balanceValue")), as_amount(item.get("balanceInit"))
            if remaining is None or total is None or total <= 0:
                continue
            reading = Reading(remaining=remaining, used=total - remaining, total=total,
                              unit=normalize_unit(item.get("unitName")), score=7, path=".balanceValue")
            if item.get("isFree") is False:
                return reading  # 已购档：直接采用
            best = best or reading  # 免费档先记着，有已购档时会被替换
    return best


def _quota_items(node: object) -> list[dict]:
    """数据里所有同时带 balanceValue 和 balanceInit 的对象。"""
    if isinstance(node, dict):
        if "balanceValue" in node and "balanceInit" in node:
            return [node]
        found: list[dict] = []
        for value in node.values():
            found += _quota_items(value)
        return found
    if isinstance(node, list):
        found = [item for value in node for item in _quota_items(value)]
        return found
    return []


def extract_credit_plan(payloads: list[tuple[str, object]], now: datetime | None = None) -> "Reading | None":
    """按月购买套餐的站点（蚂蚁 Token Plan）：几个套餐同时生效时，取最早到期的那一个，也就是当前在用的。

    页面「规模版」那一块显示的已用 / 总量 / 剩余 / 到期天数，都是这一档的。
    """
    for _url, payload in payloads:
        packages = _number_named_list(payload, "activePackages")
        if not packages:
            continue
        with_expiry = [item for item in packages if isinstance(item.get("expireDays"), (int, float))]
        if not with_expiry:
            continue
        current = min(with_expiry, key=lambda item: item["expireDays"])
        total = current.get("totalCredit")
        remaining = current.get("remainingCredit")
        if not isinstance(total, (int, float)) or not isinstance(remaining, (int, float)):
            continue
        return Reading(remaining=remaining, used=total - remaining, total=total, score=9,
                       expires_at=(now or now_local()) + timedelta(days=current["expireDays"]),
                       path="activePackages[当前月]")
    return None


def _number_named_list(node: object, name: str) -> list[dict]:
    """整份数据里第一个叫这个名字的列表（列表里都是对象）。"""
    if isinstance(node, dict):
        value = node.get(name)
        if isinstance(value, list) and all(isinstance(item, dict) for item in value):
            return value
        for item in node.values():
            found = _number_named_list(item, name)
            if found:
                return found
    elif isinstance(node, list):
        for item in node:
            found = _number_named_list(item, name)
            if found:
                return found
    return []


def extract_newapi(payloads: list[tuple[str, object]]) -> "Reading | None":
    """NewAPI 类站点：/api/user/self 的 quota 是剩余额度，单位是「每个美元对应多少额度」（/api/status 的 quota_per_unit）。"""
    per_unit = next((n for _url, payload in payloads if (n := _number_named(payload, "quota_per_unit"))), None)
    if not per_unit or per_unit <= 0:
        return None
    for _url, payload in payloads:
        quota, used = _number_named(payload, "quota"), _number_named(payload, "used_quota")
        if quota is None or used is None:
            continue
        return Reading(remaining=quota / per_unit, used=used / per_unit, unit="美元", score=8,
                       path=".quota ÷ quota_per_unit")
    return None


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
