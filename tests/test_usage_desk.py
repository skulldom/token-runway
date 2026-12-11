"""用量台取数测试：假的响应、假的本机服务，不碰真实内网。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fake_desk import FakeDesk

from token_runway.usage_desk import UsageDeskError, fetch_snapshots, parse_snapshots

TZ = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 11, 10, 0, 0, tzinfo=TZ)

NESTED = {
    "ok": True,
    "updated_at": "2026-12-11T10:00:00+08:00",
    "snapshots": [
        {"provider": "minimax", "name": "MiniMax Coding Plan", "windows": [
            {"label": "5 小时", "used": 20, "total": 100, "remaining_ratio": 0.8,
             "reset_at": "2026-12-11T15:00:00+08:00"},
            {"label": "周", "used": 300, "total": 1000, "remaining_ratio": 0.7,
             "reset_at": "2026-12-15T00:00:00+08:00"},
        ]},
        {"provider": "zhipu", "name": "智谱 GLM Coding Plan", "windows": [
            {"label": "月", "used": 500, "total": 2000, "reset_at": "2026-12-31T00:00:00+08:00"}]},
        {"provider": "volcengine", "name": "火山方舟 Coding Plan", "windows": []},
        {"provider": "ant", "name": "蚂蚁数科 Coding Plan", "error": "invalid api key"},
    ],
}
FLAT = [
    {"provider": "minimax", "window": "5h", "used": "12", "total": "100",
     "remaining_percent": 88, "reset_in_seconds": 3600},
    {"provider": "minimax", "window": "week", "used": "40", "total": "100",
     "remaining_percent": 60, "reset_in_seconds": 86400 * 3},
    {"provider": "ant", "status": "error", "message": "密钥无效"},
]
MAPPED = {"data": {"volcengine": {"windows": {
    "5h": {"used": 1, "limit": 10, "next_reset": int(NOW.timestamp()) + 600},
    "month": {"used": 9, "limit": 10, "next_reset": int(NOW.timestamp()) + 86400},
}}}}


def test_nested_shape_recognises_four_providers():
    providers = parse_snapshots(NESTED, NOW)
    assert [p.name for p in providers] == [
        "MiniMax Coding Plan", "智谱 GLM Coding Plan", "火山方舟 Coding Plan", "蚂蚁数科 Coding Plan",
    ]


def test_window_keeps_used_total_ratio_and_reset():
    five_hours, week = parse_snapshots(NESTED, NOW)[0].windows
    assert (five_hours.label, five_hours.used, five_hours.total, five_hours.remaining_ratio) == ("5 小时", 20, 100, 0.8)
    assert five_hours.reset_at == datetime(2026, 12, 11, 15, 0, tzinfo=TZ)
    assert (week.label, week.remaining_ratio) == ("周", 0.7)


def test_ratio_is_computed_from_used_and_total_when_missing():
    month = parse_snapshots(NESTED, NOW)[1].windows[0]
    assert month.remaining_ratio == pytest.approx(0.75)


def test_failed_provider_keeps_error_and_has_no_windows():
    ant = parse_snapshots(NESTED, NOW)[3]
    assert ant.ok is False
    assert ant.error == "invalid api key"
    assert ant.windows == []


def test_flat_rows_merge_windows_of_one_provider():
    minimax, ant = parse_snapshots(FLAT, NOW)
    assert [w.label for w in minimax.windows] == ["5h", "week"]
    assert minimax.windows[0].remaining_ratio == pytest.approx(0.88)  # 百分数归一成 0~1
    assert minimax.windows[0].reset_at == NOW + timedelta(seconds=3600)  # 倒计时秒数换算成时间
    assert (ant.ok, ant.error) == (False, "密钥无效")


def test_mapped_shape_reads_window_dict_and_epoch_reset():
    volc = parse_snapshots(MAPPED, NOW)[0]
    assert [w.label for w in volc.windows] == ["5h", "month"]
    assert volc.windows[0].total == 10
    assert volc.windows[0].reset_at == NOW + timedelta(seconds=600)


def test_unknown_provider_is_kept():
    providers = parse_snapshots([{"provider": "other", "name": "某某", "used": 1, "total": 2}], NOW)
    assert [(p.key, p.name) for p in providers] == [("other", "某某")]


def test_unknown_shape_is_rejected():
    with pytest.raises(UsageDeskError):
        parse_snapshots("这不是用量台的返回", NOW)


def test_fetch_reads_fake_local_desk():
    with FakeDesk(NESTED) as desk:
        providers = fetch_snapshots(desk.base_url)
    assert len(providers) == 4
    assert desk.requests == 1


def test_fetch_error_message_does_not_leak_address():
    with pytest.raises(UsageDeskError) as caught:
        fetch_snapshots("http://127.0.0.1:1", timeout=2.0)
    assert "127.0.0.1" not in str(caught.value)


# 本机用量台实际的返回格式：每家一条，数据包在 data 里，窗口带剩余百分比和重置倒计时（秒）
REAL_DESK = {
    "minimax-codingplan": {"provider_id": "minimax-codingplan", "provider_type": "minimax",
                           "display_name": "MiniMax Coding Plan", "ok": True, "error": None,
                           "data": {"windows": [
                               {"name": "5h", "used": 3, "total": 3, "remaining_pct": 53, "reset_in_sec": 790, "status": 1},
                               {"name": "weekly", "used": 0, "total": 0, "remaining_pct": 96, "reset_in_sec": 205990}]}},
    "glm-pro": {"provider_id": "glm-pro", "provider_type": "glm", "display_name": "智谱 GLM Coding Plan",
                "ok": True, "error": None,
                "data": {"windows": [{"name": "5h", "used": 90, "total": 100, "remaining_pct": 10, "reset_in_sec": 8039}]}},
    "volcengine-coding-plan": {"provider_id": "volcengine-coding-plan", "ok": True, "error": None, "data": {"windows": []}},
    "antdigital-coding-plan": {"provider_id": "antdigital-coding-plan", "ok": False, "data": None,
                               "error": "蚂蚁数科 HTTP 404: APIKeyNotFound"},
}


def test_real_desk_format_is_understood():
    providers = parse_snapshots(REAL_DESK, NOW)
    assert [p.name for p in providers] == ["MiniMax Coding Plan", "智谱 GLM Coding Plan", "火山方舟 Coding Plan", "蚂蚁数科 Coding Plan"]
    five_hours, week = providers[0].windows
    assert (five_hours.label, five_hours.remaining_ratio) == ("5h", 0.53)
    assert five_hours.reset_at == NOW + timedelta(seconds=790)
    assert (five_hours.used, five_hours.total) == (None, None)  # 3 / 3 是请求次数，和「剩 53%」对不上，不显示
    assert (week.label, week.remaining_ratio) == ("weekly", 0.96)
    glm = providers[1].windows[0]
    assert (glm.used, glm.total, glm.remaining_ratio) == (90, 100, 0.10)  # 对得上的照常显示


def test_desk_that_reports_network_errors_keeps_each_cards_reason():
    payload = {key: {**value, "ok": False, "data": None, "error": "网络错误:"} for key, value in REAL_DESK.items()}
    providers = parse_snapshots(payload, NOW)
    assert all(not p.ok and p.error == "网络错误:" for p in providers)
