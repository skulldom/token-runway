"""快照和天数测试：覆盖充值、到期日更短、周额度不带上一周。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from token_runway.runway import estimate_balance, estimate_weekly
from token_runway.snapshots import Snapshot, SnapshotStore

TZ = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 11, 10, 0, tzinfo=TZ)
RESET = NOW + timedelta(days=3)  # 周额度：3 天后重置，本周从 4 天前开始


def snap(days_ago: float, remaining: float | None = None, used: float | None = None,
         total: float | None = None, reset_at: datetime | None = None,
         expires_at: datetime | None = None) -> Snapshot:
    return Snapshot(wallet_id="w", captured_at=NOW - timedelta(days=days_ago), remaining=remaining,
                    used=used, total=total, reset_at=reset_at, expires_at=expires_at)


def test_recharge_is_not_counted_as_consumption():
    # 100 → 60（降 40），充值到 160，再降到 130（降 30）：下降合计 70，首尾隔 5 天
    history = [snap(6, 100), snap(5, 60), snap(4, 160), snap(1, 130)]
    result = estimate_balance(history, NOW)
    assert result.daily_drop == pytest.approx(14.0)
    assert result.days == pytest.approx(130 / 14)
    assert result.basis == "consumption"


def test_no_drop_in_seven_days():
    result = estimate_balance([snap(5, 100), snap(1, 100)], NOW)
    assert result.days is None
    assert result.note == "近 7 天没有下降"


def test_less_than_one_day_of_snapshots():
    history = [snap(0.05, 100), snap(0, 99)]
    result = estimate_balance(history, NOW)
    assert result.days is None
    assert result.note == "还没有够用的消耗记录"


def test_single_snapshot_is_not_enough():
    assert estimate_balance([snap(3, 100)], NOW).note == "还没有够用的消耗记录"
    assert estimate_balance([], NOW).note == "还没有够用的消耗记录"


def test_snapshots_older_than_seven_days_are_ignored():
    history = [snap(9, 1000), snap(6.5, 100), snap(1, 90)]  # 9 天前那条在 7 天窗口外
    result = estimate_balance(history, NOW)
    assert result.daily_drop == pytest.approx(10 / 5.5)


def test_expiry_shorter_than_consumption_wins():
    history = [snap(5, 100), snap(0, 50)]  # 每天降 10，还能撑 5 天
    result = estimate_balance(history, NOW, expires_at=NOW + timedelta(days=3))
    assert (result.days, result.basis) == (pytest.approx(3), "expiry")
    assert result.days_by_consumption == pytest.approx(5)


def test_consumption_shorter_than_expiry_wins():
    history = [snap(5, 100), snap(0, 50)]
    result = estimate_balance(history, NOW, expires_at=NOW + timedelta(days=30))
    assert (result.days, result.basis) == (pytest.approx(5), "consumption")


def test_expiry_alone_when_snapshots_are_too_few():
    result = estimate_balance([snap(0.1, 100)], NOW, expires_at=NOW + timedelta(days=3))
    assert (result.days, result.basis) == (pytest.approx(3), "expiry")
    assert result.note == "还没有够用的消耗记录"


def test_weekly_uses_time_to_reset_as_days():
    result = estimate_weekly([snap(3, used=10, reset_at=RESET), snap(1, used=40, reset_at=RESET)], NOW, 40, 100, RESET)
    assert (result.days, result.basis) == (pytest.approx(3), "reset")
    assert result.daily_drop == pytest.approx(15.0)
    assert result.exhaust_before_reset is False  # 剩 60，每天 15，能撑 4 天，重置前用不完


def test_weekly_flags_exhaustion_before_reset():
    result = estimate_weekly([snap(3, used=10, reset_at=RESET), snap(1, used=40, reset_at=RESET)], NOW, 40, 50, RESET)
    assert result.days_by_consumption == pytest.approx(2 / 3)
    assert result.exhaust_before_reset is True


def test_weekly_does_not_carry_last_week():
    history = [
        snap(8, used=500, reset_at=RESET - timedelta(days=7)),
        snap(6, used=100, reset_at=RESET - timedelta(days=7)),
        snap(3, used=20, reset_at=RESET),
        snap(1, used=40, reset_at=RESET),
    ]
    result = estimate_weekly(history, NOW, 40, 100, RESET)
    assert result.daily_drop == pytest.approx(10.0)  # 只算本周的 20 → 40


def test_weekly_ignores_reset_that_lowered_used():
    history = [snap(3, used=50, reset_at=RESET), snap(2, used=5, reset_at=RESET), snap(1, used=20, reset_at=RESET)]
    result = estimate_weekly(history, NOW, 20, 100, RESET)
    assert result.daily_drop == pytest.approx(7.5)  # 只算 5 → 20 这段上升


def test_weekly_works_when_site_gives_only_a_rough_reset_time():
    # 网站只给「约 2 天后重置」这种粗略时间：每条快照记下的重置时间各不相同，仍然算本周
    history = [snap(3, used=20, reset_at=RESET - timedelta(hours=5)), snap(1, used=40, reset_at=RESET + timedelta(hours=2))]
    result = estimate_weekly(history, NOW, 40, 100, RESET)
    assert result.daily_drop == pytest.approx(10.0)
    assert result.exhaust_before_reset is False


def test_weekly_without_enough_snapshots():
    result = estimate_weekly([snap(0.1, used=5, reset_at=RESET)], NOW, 5, 100, RESET)
    assert result.days == pytest.approx(3)
    assert result.exhaust_before_reset is None
    assert result.note == "本周快照还不够，算不出会不会用完"


def test_weekly_without_reset_time():
    assert estimate_weekly([], NOW, 5, 100, None).note == "没有下次重置时间，只显示本周剩余"


def test_snapshot_store_round_trip(tmp_path):
    store = SnapshotStore(tmp_path / "snapshots.db")
    store.add(snap(2, remaining=10.5, total=20, expires_at=RESET))
    store.add(snap(1, remaining=9.5))
    store.add(snap(0, remaining=9.0))
    history = store.recent("w", NOW - timedelta(days=7))
    assert [s.remaining for s in history] == [10.5, 9.5, 9.0]
    assert history[0].expires_at == RESET
    assert store.recent("other", NOW - timedelta(days=7)) == []
    assert store.recent("w", NOW - timedelta(hours=30)) == history[1:]  # 只剩最近 30 小时的两条
    assert store.prune(NOW - timedelta(hours=1)) == 2  # 删掉 1 小时前的两条
    assert len(store.recent("w", NOW - timedelta(days=7))) == 1
