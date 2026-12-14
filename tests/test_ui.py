"""界面测试：用 Chromium 加载看板页面，喂假的状态，检查画出来的卡片。不连程序后端。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from chromium_check import chromium_ready
from playwright.sync_api import sync_playwright

UI_FILE = Path(__file__).resolve().parent.parent / "token_runway" / "ui" / "index.html"
TZ = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 11, 10, 0, tzinfo=TZ)

pytestmark = pytest.mark.skipif(not chromium_ready(), reason="没装 Playwright 的 Chromium")


def iso(days: float = 0) -> str:
    return (NOW + timedelta(days=days)).isoformat(timespec="seconds")


def wallet(**overrides) -> dict:
    card = {"id": "w", "title": "测试钱包", "status": "ok", "message": "", "weekly": False,
            "remaining": 100.0, "used": None, "total": None, "unit": "美元", "expires_at": None,
            "reset_at": None, "days": 5.0, "basis": "consumption", "daily_drop": 20.0, "note": "",
            "exhaust_before_reset": None, "level": "ok", "source": ".data.balance", "updated_at": iso(),
            "stale": False, "has_credentials": True, "has_session": True}
    card.update(overrides)
    return card


def provider(**overrides) -> dict:
    card = {"key": "minimax", "name": "MiniMax Coding Plan", "ok": True, "error": None, "level": "warn",
            "windows": [{"label": "周", "used": 750.0, "total": 1000.0, "ratio": 0.25,
                         "reset_at": iso(3), "level": "warn"}]}
    card.update(overrides)
    return card


def state(**overrides) -> dict:
    board = {"refreshing": False, "last_refresh_at": iso(), "next_refresh_at": iso(), "refresh_minutes": 15,
             "desk_configured": True, "desk_error": None, "providers": [provider()], "wallets": [wallet()]}
    board.update(overrides)
    return board


@pytest.fixture
def page():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        opened = browser.new_page(viewport={"width": 960, "height": 820})
        errors: list[str] = []
        opened.on("pageerror", lambda error: errors.append(str(error)))
        opened.goto(UI_FILE.as_uri())
        yield opened
        browser.close()
        assert errors == []


def show(page, board: dict) -> None:
    page.evaluate("board => window.tokenRunway.update(board)", board)


def test_ok_wallet_shows_value_unit_and_runway(page):
    show(page, state())
    text = page.locator("#wallets .card").inner_text()
    assert "100" in text and "美元" in text
    assert "5.0" in text and "天还能用" in text
    assert "近 7 天每天降 20" in text and "按消耗" in text


def test_unconfigured_wallet_offers_to_fill_credentials(page):
    show(page, state(wallets=[wallet(status="need_credentials", remaining=None, days=None, level="none",
                                     has_credentials=False, has_session=False)]))
    card = page.locator("#wallets .card")
    assert "未配置" in card.inner_text()
    assert card.locator('[data-action="open-form"]').count() == 1


def test_under_one_day_is_shown_in_hours(page):
    show(page, state(wallets=[wallet(days=0.5, daily_drop=200, level="danger")]))
    assert "小时" in page.locator("#wallets .card .runway").inner_text()


def test_expiry_basis_mentions_the_date(page):
    show(page, state(wallets=[wallet(days=3, basis="expiry", expires_at=iso(3))]))
    assert "按到期" in page.locator("#wallets .card .runway").inner_text()
    assert f"到期日 {iso(3)[:10]}" in page.locator("#wallets .card").inner_text()


def test_clear_credentials_is_only_offered_when_credentials_exist(page):
    unconfigured = wallet(status="need_credentials", remaining=None, days=None, level="none",
                          has_credentials=False, has_session=False)
    show(page, state(wallets=[wallet(), unconfigured | {"id": "w2"}]))
    assert page.locator('#wallets [data-key="w"] [data-action="forget"]').count() == 1
    assert page.locator('#wallets [data-key="w2"] [data-action="forget"]').count() == 0


def test_each_window_has_its_own_colour(page):
    windows = [{"label": "5 小时", "used": 900, "total": 1000, "ratio": 0.1, "reset_at": iso(0.1), "level": "danger"},
               {"label": "周", "used": 300, "total": 1000, "ratio": 0.7, "reset_at": iso(3), "level": "ok"}]
    show(page, state(providers=[provider(windows=windows)]))
    tones = page.locator("#desk .window").evaluate_all("nodes => nodes.map(n => n.dataset.tone)")
    assert tones == ["danger", "ok"]


def test_weekly_wallet_tells_if_it_runs_out_before_reset(page):
    show(page, state(wallets=[wallet(weekly=True, used=450, total=500, days=3, basis="reset",
                                     exhaust_before_reset=True, level="danger")]))
    text = page.locator("#wallets .card").inner_text()
    assert "3" in text and "天" in text and "重置前会用完" in text


def test_stale_value_is_labelled(page):
    show(page, state(wallets=[wallet(status="error", message="打不开页面", stale=True, level="danger")]))
    card = page.locator("#wallets .card")
    assert "上次读到的数字" in card.inner_text()
    assert "读取失败" in card.inner_text()


def test_provider_window_shows_ratio_and_countdown(page):
    show(page, state())
    text = page.locator("#desk .card").inner_text()
    assert "剩 25%" in text and "重置" in text
    assert "已用 750 / 共 1,000" in text


def test_failed_provider_shows_reason(page):
    show(page, state(providers=[provider(ok=False, error="密钥无效", windows=[], level="danger")]))
    card = page.locator("#desk .card")
    assert "读取失败" in card.inner_text() and "密钥无效" in card.inner_text()


def test_desk_without_address_shows_a_hint(page):
    show(page, state(desk_configured=False, desk_error="还没有填写用量台地址", providers=[]))
    assert "还没有填写用量台地址" in page.locator("#desk").inner_text()


def test_open_form_keeps_typing_across_updates(page):
    show(page, state(wallets=[wallet(status="need_credentials", remaining=None, days=None, level="none",
                                     has_credentials=False, has_session=False)]))
    page.locator('[data-action="open-form"]').click()
    page.locator('input[name="username"]').fill("someone@example.com")
    show(page, state(wallets=[wallet(status="need_credentials", remaining=None, days=None, level="none",
                                     has_credentials=False, has_session=False)]))
    assert page.locator('input[name="username"]').input_value() == "someone@example.com"


def test_text_from_sites_is_escaped(page):
    show(page, state(wallets=[wallet(message='<img src=x onerror="window.__x=1">')]))
    assert page.evaluate("window.__x") is None
    assert page.locator("#wallets .card img").count() == 0


def test_page_fits_narrow_window(page):
    show(page, state())
    assert page.evaluate("document.documentElement.scrollWidth") <= page.evaluate("document.documentElement.clientWidth")


def model_info(**overrides) -> dict:
    info = {"state": "ok", "message": "", "names": ["glm-4.6", "glm-4.5"], "added": [], "removed": [],
            "checked_at": iso(), "source": "接口", "baseline": True}
    info.update(overrides)
    return info


def test_card_without_model_info_shows_nothing_about_models(page):
    show(page, state())
    assert page.locator("#wallets .models").count() == 0


def test_first_record_says_it_recorded_the_current_models(page):
    show(page, state(wallets=[wallet(models=model_info())]))
    block = page.locator("#wallets .models")
    assert "已记录当前模型（2 个）" in block.inner_text()
    assert not block.evaluate("node => node.open")  # 没有变化时收起


def test_new_and_removed_models_are_spelled_out_but_kept_folded(page):
    # 有新增或下架时：标题里写出来让人知道，但默认收起，点开才看名单
    info = model_info(names=["glm-4.6", "glm-5"], added=["glm-5"], removed=["glm-4.5"], baseline=False)
    show(page, state(wallets=[wallet(models=info)]))
    block = page.locator("#wallets .models")
    summary = block.locator("summary").inner_text()
    assert "新增 1 个模型：glm-5" in summary and "下架 1 个模型：glm-4.5" in summary
    assert not block.evaluate("node => node.open")  # 默认收起
    assert "下架 1 个模型：glm-4.5" in block.inner_text()  # 收起时变化写在标题里，展开后名单在下面


def test_failed_model_query_keeps_showing_the_old_list(page):
    info = model_info(state="failed", message="这次没读到模型")
    show(page, state(wallets=[wallet(models=info)]))
    assert "这次没读到模型，先显示上次的名单" in page.locator("#wallets .models summary").inner_text()


def test_desk_without_models_says_so_on_its_card(page):
    info = model_info(state="not_provided", message="用量台没给模型", names=[])
    show(page, state(providers=[provider(models=info)]))
    assert "用量台没给模型" in page.locator("#desk .card").inner_text()


def test_a_failed_read_is_stated_even_when_an_older_change_is_still_listed(page):
    info = model_info(state="not_found", message="这次没读到模型", added=["glm-5"], baseline=False)
    show(page, state(wallets=[wallet(models=info)]))
    block = page.locator("#wallets .models")
    assert "这次没读到模型，先显示上次的名单" in block.locator("summary").inner_text()
    # 上次的「新增」还在，但默认收起：内容在详情里，点开才看
    assert "新增 1 个模型：glm-5" in block.locator(".change").inner_html()
    assert not block.evaluate("node => node.open")


def test_desk_that_stopped_giving_models_says_so_even_if_it_gave_them_before(page):
    info = model_info(state="not_provided", message="用量台没给模型")
    show(page, state(providers=[provider(models=info)]))
    assert "用量台没给模型，先显示上次的名单" in page.locator("#desk .models summary").inner_text()


def test_relay_cards_can_be_hidden(page):
    show(page, state())
    assert page.locator("#wallets .card").count() == 1
    assert page.locator("#hide-wallets").is_checked() is False
    show(page, state(wallets=[wallet()], hide_wallets=True))  # 收起来：卡片不显示，开关是勾上的
    assert page.locator("#wallets").inner_text() == ""
    assert page.locator("#wallets .card").count() == 0
    assert page.locator("#hide-wallets").is_checked()
    show(page, state(wallets=[wallet()], hide_wallets=False))  # 取消隐藏后卡片回来
    assert page.locator("#wallets .card").count() == 1


def test_points_are_shown_with_a_dollar_equivalent(page):
    info = dict(wallet(), remaining=95186365, unit="积分", points_per_usd=1000000)
    show(page, state(wallets=[info]))
    assert "约 95.19 美元" in page.locator("#wallets .card").inner_text()


def test_login_state_can_be_cleared_even_without_a_stored_password(page):
    card = dict(wallet(), status="not_found", has_credentials=False, has_session=True)
    show(page, state(wallets=[card]))
    assert page.locator('#wallets [data-action="forget"]').inner_text() == "清除登录状态"


def test_a_wallet_with_a_total_shows_the_remaining_percent(page):
    # 蚂蚁 Token Plan 这类有总量的卡片：数字旁边写「剩 40%」，并画进度条
    info = dict(wallet(), remaining=80129.27, used=119870.73, total=200000, unit="积分")
    show(page, state(wallets=[info]))
    card = page.locator("#wallets .card")
    assert "剩 40.1%" in card.locator(".value").inner_text()
    assert card.locator(".meter").count() == 1  # 有总量就有进度条
    assert "已用 119,870.73 / 共 200,000" in card.inner_text()  # 数字带千分位
    no_total = dict(wallet(), remaining=50, unit="美元")
    show(page, state(wallets=[no_total]))
    assert page.locator("#wallets .value-share").count() == 0  # 没有总量就不硬算百分比
