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
    browser_session = BrowserSession(SecretsStore(tmp_path / "secrets.dpapi"))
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
    site.auto_pass_verification = True
    site.auto_pass_delay_ms = 13_000  # 比自动等待的 12 秒更久，所以会先提示「等待验证」
    statuses: list[tuple[str, str]] = []
    result = login_visible(
        session, wallet(site), {"username": USER, "password": site.password}, 60,
        lambda wallet_id, status, message: statuses.append((wallet_id, status)),
    )
    assert result.status == "ok"
    assert result.reading.remaining == 12.5
    assert statuses == [("fake", "waiting_verification")]
    assert session.store.session("fake")["cookies"]


def test_visible_login_times_out(site, session):
    site.require_verification = True
    result = login_visible(
        session, wallet(site), {"username": USER, "password": site.password}, 6, lambda *args: None,
    )
    assert result.status == "login_failed"
    assert "验证超时" in result.message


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
    context = session._browser(visible=False).new_context()
    assert _active_page(context) is None
    page = context.new_page()
    assert _active_page(context) is page
    page.close()
    assert _active_page(context) is None
    context.close()
