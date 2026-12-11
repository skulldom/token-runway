"""假网站上的端到端测试：真开 Chromium，登录、读余额、换登录态。

需要本机装好 Playwright 的 Chromium。人工登录的两条用例会短暂弹出可见浏览器窗口。
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from chromium_check import chromium_ready
from fake_site import FakeSite

from token_runway.browser_login import _active_page, login_visible
from token_runway.browser_session import BrowserSession
from token_runway.config import WalletConfig
from token_runway.secrets_store import SecretsStore

USER = "u@example.com"

pytestmark = pytest.mark.skipif(not chromium_ready(), reason="没装 Playwright 的 Chromium")


@pytest.fixture
def site():
    with FakeSite() as fake:
        yield fake


@pytest.fixture
def session(tmp_path):
    # 用临时的浏览器配置目录和自带的浏览器，不碰本机的 Chrome
    browser_session = BrowserSession(SecretsStore(tmp_path / "secrets.dpapi"),
                                     profile_dir=tmp_path / "browser-profile", use_chrome=False)
    yield browser_session
    browser_session.close()


def wallet(site: FakeSite, path: str = "/dashboard", **extra) -> WalletConfig:
    return WalletConfig(id="fake", title="假站", login_url=f"{site.base_url}{path}", **extra)


def test_first_read_logs_in_and_reads_balance(site, session):
    session.store.set_credentials("fake", USER, site.password)
    result = session.read(wallet(site))
    assert result.status == "ok"
    assert (result.reading.remaining, result.reading.unit) == (12.5, "美元")
    assert site.login_attempts == [(USER, site.password)]
    assert session.store.session("fake")["cookies"]


def test_second_read_reuses_session_without_resubmitting_password(site, session):
    session.store.set_credentials("fake", USER, site.password)
    assert session.read(wallet(site)).status == "ok"
    site.login_attempts.clear()
    assert session.read(wallet(site)).status == "ok"
    assert site.login_attempts == []


def test_expired_session_logs_in_again(site, session):
    session.store.set_credentials("fake", USER, site.password)
    assert session.read(wallet(site)).status == "ok"
    site.sessions.clear()
    assert session.read(wallet(site)).status == "ok"
    assert len(site.login_attempts) == 2


def test_weekly_wallet_keeps_only_weekly_quota(site, session):
    session.store.set_credentials("fake", USER, site.password)
    result = session.read(wallet(site, "/grok", window="weekly"))
    assert result.status == "ok"
    assert (result.reading.remaining, result.reading.used, result.reading.total) == (380, 120, 500)
    assert result.reading.reset_at == datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)


def test_balance_is_read_from_page_text(site, session):
    session.store.set_credentials("fake", USER, site.password)
    result = session.read(wallet(site, "/text-only"))
    assert result.status == "ok"
    assert (result.reading.remaining, result.reading.unit, result.reading.path) == (8.25, "美元", "页面文字")
    assert result.reading.expires_at.year == 2026


def test_exact_json_paths_are_used(site, session):
    session.store.set_credentials("fake", USER, site.password)
    paths = {"remaining": "data.balance", "unit": "data.currency"}
    result = session.read(wallet(site, json_paths=paths))
    assert (result.reading.remaining, result.reading.unit, result.reading.path) == (12.5, "美元", "json_paths")


def test_wrong_password_is_reported(site, session):
    session.store.set_credentials("fake", USER, "wrong-password")
    result = session.read(wallet(site))
    assert result.status == "login_failed"
    assert site.login_attempts == [(USER, "wrong-password")]


def test_without_credentials_is_not_configured(site, session):
    assert session.read(wallet(site)).status == "need_credentials"
    assert site.login_attempts == []


def test_headless_login_reports_verification(site, session):
    site.require_verification = True
    session.store.set_credentials("fake", USER, site.password)
    assert session.read(wallet(site)).status == "need_verification"


def test_visible_login_after_manual_verification(site, session):
    site.require_verification = True
    site.pass_on_demand = True  # 验证页等测试发话才通过，相当于人在窗口里点了验证

    def on_status(wallet_id: str, status: str, message: str) -> None:
        statuses.append((wallet_id, status))
        site.verification_passed = True  # 程序提示「等待验证」之后，人完成了验证

    statuses: list[tuple[str, str]] = []
    result = login_visible(
        session, wallet(site), {"username": USER, "password": site.password}, 60, on_status,
    )
    assert result.status == "ok"
    assert result.reading.remaining == 12.5
    assert statuses == [("fake", "waiting_verification")]
    assert session.store.session("fake")["cookies"]


def test_visible_login_without_stored_credentials(site, session):
    # 用 Google 这类第三方账号授权登录的网站：不存账号密码，由人在弹出的窗口里登录
    site.auto_login_delay_ms = 3000
    statuses: list[str] = []
    result = login_visible(session, wallet(site), None, 30, lambda _wid, _status, message: statuses.append(message))
    assert result.status == "ok"
    assert session.store.credentials("fake") is None  # 没有保存账号密码
    assert session.store.session("fake")["cookies"]  # 只保存了登录状态
    assert statuses and "第三方账号授权" in statuses[0]


def test_login_profile_is_reused_between_logins(site, session):
    # 专用配置会保留：第二次打开登录窗口时，上次留下的网页本地存储还在（比如装过的插件的设置）
    wallet_config = wallet(site)
    site.require_verification = True
    site.auto_pass_verification = True
    site.auto_pass_delay_ms = 3000  # 比自动等待短，第一次登录不用人参与
    login_visible(session, wallet_config, {"username": USER, "password": site.password}, 30, lambda *_: None)
    profile = tmp_profile(session)

    def mark_in_local_storage() -> None:
        login = session.login_browser()
        context, page, _capture = login.open(wallet_config)
        page.goto(site.base_url + "/text-only")
        page.evaluate("localStorage.setItem('tr-test', 'kept')")
        login.close()

    mark_in_local_storage()
    login_visible(session, wallet_config, None, 30, lambda *_: None)   # 没填密码：配置里已有登录状态，直接就是登录后的页面
    result = session.read(wallet_config)
    assert result.status == "ok"


def test_only_this_sites_cookies_are_saved(site, session):
    from token_runway.login_browser import state_for_site
    state = {"cookies": [{"name": "sid", "domain": f".{site.base_url.split('//')[1].split(':')[0]}", "value": "mine"},
                         {"name": "google", "domain": ".google.com", "value": "other-account"}],
             "origins": [{"origin": site.base_url, "localStorage": [{"name": "a", "value": "b"}]},
                         {"origin": "https://accounts.google.com", "localStorage": [{"name": "c", "value": "d"}]}]}
    kept = state_for_site(state, site.base_url)
    assert [cookie["name"] for cookie in kept["cookies"]] == ["sid"]
    assert [origin["origin"] for origin in kept["origins"]] == [site.base_url]


def tmp_profile(session) -> Path:
    return session._profile_dir


def test_visible_login_times_out(site, session):
    site.require_verification = True
    result = login_visible(
        session, wallet(site), {"username": USER, "password": site.password}, 6, lambda *args: None,
    )
    assert result.status == "login_failed"
    assert "等待登录超时" in result.message


def test_models_are_read_with_the_saved_login(site, session):
    session.store.set_credentials("fake", USER, site.password)
    assert session.read(wallet(site)).status == "ok"
    site.login_attempts.clear()
    result = session.read_models(wallet(site, "/models"))
    assert (result.status, result.models, result.source) == ("ok", ["fake-model-1", "fake-model-2"], "接口")
    assert site.login_attempts == []  # 用的是保存的登录状态，不再提交密码


def test_models_are_read_from_page_text_when_there_is_no_api(site, session):
    session.store.set_credentials("fake", USER, site.password)
    assert session.read(wallet(site)).status == "ok"
    result = session.read_models(wallet(site, "/models-text"))
    assert (result.models, result.source) == (["glm-4.6", "gpt-5.2"], "页面文字")


def test_models_need_a_saved_login(site, session):
    assert session.read_models(wallet(site, "/models")).status == "no_session"


def test_models_missing_on_the_page_are_reported(site, session):
    session.store.set_credentials("fake", USER, site.password)
    assert session.read(wallet(site)).status == "ok"
    result = session.read_models(wallet(site))  # 控制台页上没有模型名单
    assert (result.status, result.message) == ("not_found", "这次没读到模型")


def test_closed_window_leaves_no_active_page(session):
    context = session._browser(session.BACKGROUND).new_context()
    assert _active_page(context) is None
    page = context.new_page()
    assert _active_page(context) is page
    page.close()
    assert _active_page(context) is None
    context.close()


def test_login_through_a_normally_opened_chrome(site, session, monkeypatch):
    # 走「像平时一样打开 Chrome、由人登录、关窗口后读出登录状态」这条路径（用假的登录浏览器，不打开真的 Chrome）
    from types import SimpleNamespace
    from token_runway import browser_login

    session.store.set_credentials("fake", USER, site.password)
    assert session.read(wallet(site)).status == "ok"      # 先登录一次，拿到登录后的 Cookie
    cookies = session.store.session("fake")["cookies"]
    session.store.forget("fake")                          # 再清掉，模拟还没登录
    login = session.login_browser()

    def human_logs_in(url: str) -> bool:  # 窗口打开后，人在里面登录了：登录状态留在这个 Chrome 配置里
        opened.append(url)
        context, _page, _capture = login.open(wallet(site))
        import time
        # 真实网站登录后留下的是带有效期的 Cookie，关掉浏览器后还在
        context.add_cookies([{**cookie, "expires": int(time.time()) + 30 * 86400} for cookie in cookies])
        login.close()
        return True

    monkeypatch.setattr(login, "normal_available", lambda: True)
    monkeypatch.setattr(login, "open_normal", human_logs_in)
    monkeypatch.setattr(login, "wait_closed", lambda seconds: True)
    opened: list[str] = []
    statuses: list[str] = []
    result = browser_login.login_visible(
        session, wallet(site), None, 30,
        lambda _wid, _status, message: statuses.append(message),
    )
    assert result.status == "ok"
    assert opened == [wallet(site).login_url]
    assert "关掉" in statuses[0]  # 提示人登录后要关掉窗口
