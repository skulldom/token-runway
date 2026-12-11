"""天数算法。

预充值钱包：只把近 7 天的下降加总（余额变多算充值，不算消耗），除以首尾快照相隔的天数。
有到期日的：按消耗估的天数和距到期天数，取更短的。
周额度钱包：只看本周这一池，上一周的下降不带进来。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .snapshots import Snapshot
from .timeutil import days_until

MIN_SPAN_DAYS = 1.0  # 首尾快照至少隔 24 小时才估天数
WINDOW = timedelta(days=7)
WEEK = timedelta(days=7)


@dataclass
class Runway:
    days: float | None = None                # 最终采用的天数
    basis: str | None = None                 # consumption 按消耗 / expiry 按到期 / reset 按重置
    daily_drop: float | None = None          # 日均下降；周额度是日均已用增加
    days_by_consumption: float | None = None
    days_by_expiry: float | None = None
    days_to_reset: float | None = None
    exhaust_before_reset: bool | None = None  # 周额度：重置前会不会用完
    note: str = ""


def _rate(window: list[Snapshot], attr: str, rising: bool) -> float | None:
    """日均消耗。余额看下降，已用看上升；变多的那半边（充值、重置）不算。数据不够返回 None。"""
    if len(window) < 2:
        return None
    span_days = (window[-1].captured_at - window[0].captured_at).total_seconds() / 86400.0
    if span_days < MIN_SPAN_DAYS:
        return None
    total = 0.0
    for earlier, later in zip(window, window[1:]):
        before, after = getattr(earlier, attr), getattr(later, attr)
        change = (after - before) if rising else (before - after)
        if change > 0:
            total += change
    return total / span_days


def _days_left(rate: float | None, remaining: float | None) -> float | None:
    if rate is None or remaining is None:
        return None
    if remaining <= 0:
        return 0.0
    return remaining / rate if rate > 0 else None


def estimate_balance(snapshots: list[Snapshot], now: datetime, expires_at: datetime | None = None) -> Runway:
    """预充值和套餐钱包：按近 7 天余额下降估天数，有到期日就取更短的。"""
    result = Runway(days_by_expiry=days_until(expires_at, now))
    window = [s for s in snapshots if s.captured_at >= now - WINDOW and s.remaining is not None]
    rate = _rate(window, "remaining", rising=False)
    remaining = window[-1].remaining if window else None
    result.daily_drop = rate
    result.days_by_consumption = _days_left(rate, remaining)
    if result.days_by_consumption is None:
        result.note = "还没有够用的消耗记录" if rate is None else "近 7 天没有下降"
        if result.days_by_expiry is not None:
            result.days, result.basis = result.days_by_expiry, "expiry"
        return result
    if result.days_by_expiry is not None and result.days_by_expiry < result.days_by_consumption:
        result.days, result.basis = result.days_by_expiry, "expiry"
    else:
        result.days, result.basis = result.days_by_consumption, "consumption"
    return result


def estimate_weekly(
    snapshots: list[Snapshot], now: datetime, used: float | None, total: float | None, reset_at: datetime | None
) -> Runway:
    """周额度钱包：天数是距下次重置；本周快照够时，再算重置前会不会用完。"""
    result = Runway(basis="reset", days_to_reset=days_until(reset_at, now))
    if reset_at is None or used is None or total is None:
        result.note = "没有下次重置时间，只显示本周剩余"
        return result
    result.days = result.days_to_reset
    # 只用本周的快照：本周从 7 天前的重置开始。重置时间按周固定，所以按时间判断就够，
    # 不依赖每条快照里记下的重置时间（网站只给「2 天后重置」这种粗略时间时，各条会差几个小时）。
    cycle_start = reset_at - WEEK
    window = [s for s in snapshots if s.captured_at >= cycle_start and s.used is not None]
    rate = _rate(window, "used", rising=True)
    result.daily_drop = rate
    result.days_by_consumption = _days_left(rate, total - used)
    if result.days_by_consumption is None:
        result.note = "本周快照还不够，算不出会不会用完"
        return result
    result.exhaust_before_reset = result.days_by_consumption < result.days_to_reset
    return result
