"""卡片数据的测试：等级怎么定、算不出天数时怎么写、上次读到的数字怎么标。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from token_runway.cards import card_from_result, provider_cards
from token_runway.config import WalletConfig
from token_runway.snapshots import Snapshot
from token_runway.usage_desk import UsageProvider, UsageWindow
from token_runway.web_extract import Reading
from token_runway.web_result import WebResult

TZ = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 11, 10, 0, tzinfo=TZ)


def wallet(weekly: bool = False) -> WalletConfig:
    return WalletConfig(id="w", title="钱包", login_url="https://w.example/", window="weekly" if weekly else "balance")


def snap(days_ago: float, remaining: float, used: float | None = None) -> Snapshot:
    return Snapshot(wallet_id="w", captured_at=NOW - timedelta(days=days_ago), remaining=remaining, used=used)


def history_with_days_left(days: float) -> list[Snapshot]:
    """5 天前有 100，按这个速度还能用 days 天。"""
    left = 100 * days / (5 + days)
    return [snap(5, 100), snap(0, left)]


def card(result: WebResult, history: list[Snapshot] = (), last=None, weekly: bool = False, now: datetime = NOW):
    return card_from_result(wallet(weekly), result, list(history), now, last, True, True)


@pytest.mark.parametrize("days,level", [(0.2, "danger"), (2, "warn"), (9, "ok")])
def test_level_follows_days_left(days, level):
    result = card(WebResult("w", "ok", reading=Reading(remaining=1)), history_with_days_left(days))
    assert result.days == pytest.approx(days)
    assert (result.level, result.basis) == (level, "consumption")


def test_not_enough_history_gives_a_note_instead_of_days():
    result = card(WebResult("w", "ok", reading=Reading(remaining=50)), [snap(0, 50)])
    assert (result.days, result.level) == (None, "none")
    assert result.note == "还没有够用的消耗记录"


def test_expiry_wins_when_it_comes_first():
    expiry = NOW + timedelta(days=1)
    reading = Reading(remaining=60, used=40, total=100, expires_at=expiry)
    result = card(WebResult("w", "ok", reading=reading), history_with_days_left(9))
    assert (result.days, result.basis, result.level) == (pytest.approx(1), "expiry", "danger")


def test_few_left_is_flagged_even_when_days_look_fine():
    reading = Reading(remaining=5, used=95, total=100)  # 只剩 5%，但按速度还能用 9 天
    result = card(WebResult("w", "ok", reading=reading), history_with_days_left(9))
    assert result.level == "warn"


def test_last_reading_keeps_its_own_time_when_a_later_read_fails():
    old_time = NOW - timedelta(hours=2)
    result = card(WebResult("w", "error", "打不开页面"), last=(Reading(remaining=10), old_time))
    assert (result.status, result.remaining, result.stale) == ("error", 10, True)
    assert result.updated_at == old_time.isoformat(timespec="seconds")


def test_weekly_card_is_levelled_from_weekly_use():
    reset = NOW + timedelta(days=3)
    reading = Reading(remaining=10, used=90, total=100, reset_at=reset)
    result = card(WebResult("w", "ok", reading=reading), weekly=True)
    assert (result.days, result.basis) == (pytest.approx(3), "reset")
    assert result.level == "danger"  # 本周只剩 10%，但快照不够，算不出重置前会不会用完


def test_provider_levels():
    tight = UsageProvider("minimax", "MiniMax Coding Plan", windows=[UsageWindow("周", 300, 1000, 0.25)])
    failing = UsageProvider("ant", "蚂蚁数科 Coding Plan", ok=False, error="密钥无效")
    healthy, broken = provider_cards([tight, failing])
    assert (healthy.level, healthy.windows[0].level) == ("warn", "warn")
    assert (broken.level, broken.ok, broken.error) == ("danger", False, "密钥无效")
