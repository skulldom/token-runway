"""网页取数测试：假的接口返回，不碰真实网站。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from token_runway.browser_pages import JsonCapture
from token_runway.config import WalletConfig
from token_runway.web_extract import extract_by_paths, extract_from_json, extract_from_payloads

TZ = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 11, 10, 0, 0, tzinfo=TZ)

B_AI = {"code": 0, "data": {"user": {"id": 9, "email": "a@example.com", "points": 1234.5}}}
SSSAICODE = {"data": {"balance": "12.50", "currency": "USD", "updatedAt": 1765418400}}
CLAUDEAGENT = {"user": {"remaining_usd": 3.25, "id": 77}}
ANT = {"data": {"tokenPlan": {"used": 1200, "total": 5000, "expireTime": "2026-12-31T23:59:59+08:00"}}}
TELEAI = {"data": {"usedMillionTokens": 3.2, "totalMillionTokens": 10, "unit": "百万 Tokens"}}
GROK = {
    "weeklyQuota": {"used": 120, "limit": 500, "resetsAt": "2026-12-15T10:00:00Z"},
    "prepaidBalance": {"balance": 20.5, "currency": "USD"},
    "monthlyBilling": {"used": 999, "limit": 1000},
    "rateLimits": {"rpm": 60},
}


def test_b_ai_points_stay_in_points():
    reading = extract_from_json(B_AI, now=NOW)
    assert (reading.remaining, reading.unit) == (1234.5, "积分")


def test_sssaicode_numeric_string_and_currency():
    reading = extract_from_json(SSSAICODE, now=NOW)
    assert (reading.remaining, reading.unit) == (12.5, "美元")


def test_claudeagent_unit_comes_from_key_name():
    reading = extract_from_json(CLAUDEAGENT, now=NOW)
    assert (reading.remaining, reading.unit) == (3.25, "美元")


def test_ant_plan_keeps_used_total_and_expiry():
    reading = extract_from_json(ANT, now=NOW)
    assert (reading.remaining, reading.used, reading.total) == (3800, 1200, 5000)
    assert reading.expires_at == datetime(2026, 12, 31, 23, 59, 59, tzinfo=TZ)


def test_teleai_keeps_page_unit():
    reading = extract_from_json(TELEAI, now=NOW)
    assert reading.remaining == 6.8
    assert reading.unit == "百万 Tokens"


def test_grok_keeps_only_weekly_quota():
    reading = extract_from_json(GROK, weekly=True, now=NOW)
    assert (reading.remaining, reading.used, reading.total) == (380, 120, 500)
    assert reading.reset_at == datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)


def test_grok_without_weekly_quota_is_not_found():
    assert extract_from_json({"prepaidBalance": {"balance": 20.5}, "monthlyBilling": {"used": 1, "limit": 2}},
                             weekly=True, now=NOW) is None


def test_grok_flat_weekly_keys():
    flat = {"weekly_used": 10, "weekly_limit": 40, "weekly_reset_at": "2026-12-15T10:00:00+08:00"}
    assert extract_from_json(flat, weekly=True, now=NOW).remaining == 30


def test_weekly_countdown_reset_is_converted_to_time():
    reading = extract_from_json({"weekly": {"used": 1, "limit": 10, "reset_in_seconds": 3600}}, weekly=True, now=NOW)
    assert reading.reset_at == NOW + timedelta(seconds=3600)


def test_prepaid_and_price_paths_are_never_used():
    for payload in ({"prepaid": {"balance": 5}}, {"price": {"balance": 5}}, {"invoice": {"used": 1, "total": 2}}):
        assert extract_from_json(payload, now=NOW) is None


def test_rate_limit_is_skipped_but_exchange_rate_is_not():
    assert extract_from_json({"rateLimits": {"remaining": 60, "limit": 60}}, now=NOW) is None
    assert extract_from_json({"rate_limit_per_minute": {"remaining": 60}}, now=NOW) is None
    # 单独的 rate 不算限速（可能是汇率或别的含义），带 rate 的余额字段照常读
    assert extract_from_json({"data": {"balance": 5, "rate": "standard"}}, now=NOW).remaining == 5


def test_monthly_allowance_is_not_mistaken_for_a_bill():
    # 每月额度是要显示的，不能因为键名里有「月」就被当成账单跳过
    reading = extract_from_json({"monthly_quota": {"remaining": 300, "total": 1000}}, now=NOW)
    assert (reading.remaining, reading.total) == (300, 1000)
    assert extract_from_json({"本月剩余额度": 88}, now=NOW).remaining == 88


def test_contradicting_values_are_rejected():
    assert extract_from_json({"available_balance": 8, "current_balance": 9}, now=NOW) is None


def test_a_field_that_says_remaining_wins_over_a_plain_balance():
    # 有的接口里 balance 是总额，current_balance 才是余额
    reading = extract_from_json({"balance": 200, "used": 84.97, "current_balance": 115.03, "daily_limit": 0}, now=NOW)
    assert (reading.remaining, reading.used, reading.total) == (pytest.approx(115.03), pytest.approx(84.97), 200)
    assert extract_from_json({"balance": 10, "available_balance": 8}, now=NOW).remaining == 8
    assert extract_from_json({"balance": 10}, now=NOW).remaining == 10


def test_a_zero_total_is_not_a_total():
    assert extract_from_json({"used": 3, "limit": 0}, now=NOW) is None


def test_subscription_site_where_another_endpoint_has_a_voucher_balance():
    # sssaicode 的样子：订单接口里 voucher.balance 是面额，订阅接口里才有真正的余额
    orders = {"data": {"limit": 20, "orders": [{"amount": 200, "voucher": {"balance": 200, "month_limit": 0}}]}}
    subscription = {"subscriptions": [{"balance": 200, "used": 84.97, "current_balance": 115.03, "daily_limit": 0}]}
    reading = extract_from_payloads([("/api/payment/orders", orders), ("/api/dashboard/subscription-status", subscription)])
    assert (reading.remaining, reading.used, reading.total) == (pytest.approx(115.03), pytest.approx(84.97), 200)


def test_newapi_style_quota_is_converted_to_dollars():
    # claudeagent 的样子：quota 是剩余额度，quota_per_unit 是每个美元对应的额度数
    status = {"data": {"quota_per_unit": 500000, "price": 1}}
    user = {"data": {"id": 2052, "quota": 5091132, "used_quota": 264635471, "request_count": 3467}}
    reading = extract_from_payloads([("/api/status", status), ("/api/user/self", user)])
    assert (reading.remaining, reading.used, reading.unit) == (pytest.approx(10.18, abs=0.01), pytest.approx(529.27, abs=0.01), "美元")


def test_timestamp_like_number_is_not_a_balance():
    assert extract_from_json({"balance": 1765430000}, now=NOW) is None


def test_amount_formats():
    assert extract_from_json({"balance": "1,234.5"}, now=NOW).remaining == 1234.5
    assert extract_from_json({"balance": "12.5 USD"}, now=NOW) is None


def test_several_payloads_agree_or_are_rejected():
    agree = [("/a", {"balance": 5}), ("/b", {"data": {"wallet": {"balance": 5}}})]
    assert extract_from_payloads(agree, now=NOW).remaining == 5
    disagree = [("/a", {"balance": 5}), ("/b", {"data": {"wallet": {"balance": 6}}})]
    assert extract_from_payloads(disagree, now=NOW) is None


def test_exact_paths_override_guessing():
    payload = {"data": {"items": [{"amount": 7, "currency": "CNY"}]}}
    paths = {"remaining": "data.items.0.amount", "unit": "data.items.0.currency"}
    reading = extract_by_paths(payload, paths, now=NOW)
    assert (reading.remaining, reading.unit) == (7, "元")
    assert extract_by_paths(payload, {"remaining": "data.items.3.amount"}, now=NOW) is None


def test_monthly_plan_site_shows_the_plan_in_use_not_the_total():
    # 蚂蚁 Token Plan：四个规模版套餐同时生效，最早到期（19 天）的那个才是当前在用的
    overview = {"data": {"totalRemainingCredit": 691188.8, "totalCredit": 800000, "nearestExpireDays": 19,
                         "activePackages": [
                             {"packageDisplayName": "规模版", "totalCredit": 200000, "remainingCredit": 91188.8, "expireDays": 19},
                             {"packageDisplayName": "规模版", "totalCredit": 200000, "remainingCredit": 200000, "expireDays": 50},
                             {"packageDisplayName": "规模版", "totalCredit": 200000, "remainingCredit": 200000, "expireDays": 79},
                             {"packageDisplayName": "规模版", "totalCredit": 200000, "remainingCredit": 200000, "expireDays": 111}]}}
    reading = extract_from_payloads([("/credit/plan/overview", overview)], now=NOW)
    assert (reading.remaining, reading.used, reading.total) == (pytest.approx(91188.8), pytest.approx(108811.2), 200000)
    assert reading.remaining / reading.total == pytest.approx(0.456, abs=0.002)
    assert reading.expires_at == NOW + timedelta(days=19)


def test_resource_list_site_shows_the_purchased_quota_not_the_free_one():
    # 天翼云：一种资源同时有免费档和已购档，单位是百万 Tokens；取已购的那一档
    payload = {"code": 200, "data": {"list": [
        {"prodName": "Xing4.1-Preview", "balanceInit": 100.0, "balanceValue": 0.0, "unitName": "百万Tokens", "isFree": True},
        {"prodName": "Xing4.1-Preview", "balanceInit": 1000.0, "balanceValue": 928.0, "unitName": "百万Tokens", "isFree": False}]}}
    reading = extract_from_payloads([("/console/productResource/list", payload)], now=NOW)
    assert (reading.remaining, reading.used, reading.total) == (928, 72, 1000)
    assert reading.unit == "百万 Tokens"


def test_resource_list_with_only_a_free_quota_still_shows_it():
    payload = {"data": {"list": [{"balanceInit": 100.0, "balanceValue": 30.0, "unitName": "百万Tokens", "isFree": True}]}}
    assert extract_from_payloads([("/x", payload)], now=NOW).remaining == 30


class _Response:
    """假的接口返回：只需要地址、响应头和 JSON 内容。"""

    def __init__(self, url: str, payload: object) -> None:
        self.url, self._payload = url, payload

    @property
    def headers(self) -> dict[str, str]:
        return {"content-type": "application/json"}

    def json(self) -> object:
        return self._payload


def _teleai_page(capture) -> None:
    """模拟天翼云额度页加载时请求到的接口：额度在 yuLiangList 里，每个模型有免费档，只有一个有已购档。"""
    base = "https://console.teleai.com.cn/teleai-api"
    free = {"balanceInit": 100.0, "balanceValue": 100.0, "unitName": "百万Tokens", "isFree": True}
    bought = {"balanceInit": 1000.0, "balanceValue": 928.0, "unitName": "百万Tokens", "isFree": False}
    for url, payload in [
        ("/upms/public/operUser/getMyInfo", {"data": {"accountName": "某人", "userType": 1}}),
        ("/consoleDashboard/getBalance", {"data": 12.5}),
        ("/console/productResource/list", {"data": {"total": 3, "list": [
            {"prodName": "Xing4.1-Preview", "yuLiangList": [free, bought], "rpmNum": "2", "tpmNum": "1000"},
            {"prodName": "Xing4.0-29B-A4B", "yuLiangList": [free], "rpmNum": "2", "tpmNum": "1000"}]}}),
        ("/console/productResource/list", {"data": {"total": 41, "list": [
            {"prodName": "DeepSeek", "yuLiangList": [free]}, {"prodName": "Xing4.1-Preview", "yuLiangList": [free, bought]}]}}),
        ("/console/productResource/receiveFreeResourcePopWinBatch", {"data": [{"specSize": 100, "specUnit": "百万Tokens"}]}),
        ("/mulu/queryMuluListAll", {"data": [{"muluName": "模型市场"}]}),
    ]:
        capture._on_response(_Response(base + url, payload))


def test_resource_list_interface_is_collected_without_extra_config():
    # 天翼云的额度接口地址里没有 balance、quota 这类词：默认也要收集到它，不用在配置里补关键词
    wallet = WalletConfig(id="teleai", title="天翼云", login_url="https://console.teleai.com.cn/x")
    capture = JsonCapture(wallet)
    _teleai_page(capture)
    # 同一个目录下的其他接口也会一起收集进来，不能干扰结果
    assert [url.rsplit("/", 1)[-1] for url, _payload in capture.payloads] == [
        "getMyInfo", "getBalance", "list", "list", "receiveFreeResourcePopWinBatch"]
    reading = extract_from_payloads(capture.payloads, now=NOW)
    assert (reading.remaining, reading.used, reading.total) == (928, 72, 1000)
    assert reading.unit == "百万 Tokens"


def test_interfaces_left_out_are_listed_for_the_log():
    # 没收集的接口地址记在清单里（只有路径，不带参数），读到余额时写进日志
    wallet = WalletConfig(id="x", title="x", login_url="https://x.test/")
    capture = JsonCapture(wallet)
    _teleai_page(capture)
    capture._on_response(_Response("https://x.test/api/list?token=abc", {"data": []}))
    capture._on_response(_Response("https://x.test/api/list?token=abc", {"data": []}))  # 同一个接口只记一次
    assert capture.skipped == ["/teleai-api/mulu/queryMuluListAll", "/api/list"]


def test_a_keyword_added_in_config_still_decides_what_is_collected():
    # 配置里写了关键词时只按配置来
    wallet = WalletConfig(id="x", title="x", login_url="https://x.test/", xhr_url_patterns=["myservice"])
    capture = JsonCapture(wallet)
    _teleai_page(capture)
    assert capture.payloads == []
    assert len(capture.skipped) == 5  # list 这个接口请求了两次，只记一次
