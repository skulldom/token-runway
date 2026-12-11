"""页面文字取数测试：直接给文字块，不开浏览器。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from token_runway.web_dom import extract_from_text

TZ = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 11, 10, 0, tzinfo=TZ)


def test_labeled_balance_with_dollar_sign():
    reading = extract_from_text(["首页", "余额", "账户余额 $12.50", "退出登录"], now=NOW)
    assert (reading.remaining, reading.unit) == (12.5, "美元")


def test_points_unit_is_kept():
    reading = extract_from_text(["剩余 1,234 积分"], now=NOW)
    assert (reading.remaining, reading.unit) == (1234, "积分")


def test_used_and_total_in_one_line():
    reading = extract_from_text(["已用 120 / 总量 500", "到期时间 2026年12月31日"], now=NOW)
    assert (reading.remaining, reading.used, reading.total) == (380, 120, 500)
    assert reading.expires_at == datetime(2026, 12, 31, tzinfo=TZ)


def test_contradicting_numbers_are_rejected():
    assert extract_from_text(["余额 10", "可用余额 8"], now=NOW) is None


def test_weekly_keeps_only_this_week():
    chunks = [
        "本周额度 已用 120 / 总量 500",
        "下次重置 3 天 4 小时",
        "预充值余额 $20.50",
        "每月账单 已用 999 / 总量 1000",
    ]
    reading = extract_from_text(chunks, weekly=True, now=NOW)
    assert (reading.remaining, reading.used, reading.total) == (380, 120, 500)
    assert reading.reset_at == NOW + timedelta(days=3, hours=4)


def test_weekly_needs_a_week_label():
    assert extract_from_text(["已用 1 / 总量 2"], weekly=True, now=NOW) is None


def test_date_containing_month_is_not_mistaken_for_monthly_bill():
    reading = extract_from_text(["剩余 3800 到期 2026年12月31日"], now=NOW)
    assert reading.remaining == 3800
    assert reading.expires_at == datetime(2026, 12, 31, tzinfo=TZ)


def test_reset_time_is_read():
    reading = extract_from_text(["余额 5", "下次重置：2026-12-15 10:00"], now=NOW)
    assert reading.reset_at == datetime(2026, 12, 15, 10, 0, tzinfo=TZ)


def test_text_without_number_is_not_found():
    assert extract_from_text(["余额", "暂无数据"], now=NOW) is None


def test_label_and_amount_in_neighbouring_blocks():
    # 「剩余额度」和「$10.18」是页面上相邻的两块，拼成一行后再识别
    reading = extract_from_text(["剩余额度 正常 $10.18 近 24 小时消耗 $0 可用时长 暂无使用记录"], now=NOW)
    assert (reading.remaining, reading.unit) == (10.18, "美元")


def test_usage_and_total_are_not_taken_as_the_balance():
    reading = extract_from_text(["余额 $115.03 已使用 $84.97 / $200.00 42%"], now=NOW)
    assert (reading.remaining, reading.used, reading.total) == (115.03, 84.97, 200)


def test_points_balance_gets_its_unit_from_the_words_before_the_label():
    reading = extract_from_text(["积分余额 95,186,365", "本月消费 0"], now=NOW)
    assert (reading.remaining, reading.unit) == (95186365, "积分")
