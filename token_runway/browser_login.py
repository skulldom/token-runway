"""登录流程：后台自动登录（不显示窗口）和人工可见登录（弹出浏览器）。

密码只在浏览器里填，不写日志。浏览器对象只能在创建它的线程里用。
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Callable

from playwright.sync_api import BrowserContext, Error as PlaywrightError, Page

from .app_logging import get_logger
from .browser_pages import auto_fill, looks_logged_out, needs_verification
from .login_browser import state_for_site
from .config import WalletConfig
from .web_result import WebResult

if TYPE_CHECKING:  # 只做类型标注，避免和 browser_session 互相 import
    from .browser_session import BrowserSession
    from .login_browser import LoginBrowser

LOG = get_logger("login")
AUTO_LOGIN_WAIT = 10   # 自动提交后，等登录跳转的秒数
STABLE_SECONDS = 5     # 连续这么多秒都在登录后的页面，才算登录完成
SETTLE_MS = 1500

StatusCallback = Callable[[str, str, str], None]


def _active_page(context: BrowserContext) -> Page | None:
    pages = [page for page in context.pages if not page.is_closed()]
    return pages[-1] if pages else None


def _wait_logged_in(context: BrowserContext, login_url: str, seconds: float) -> Page | None:
    """等登录跳转。返回已登录的页面；一直登录不上或窗口关了返回 None。"""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            page = _active_page(context)
            if page is None:
                return None
            if not looks_logged_out(page, login_url):
                return page
            page.wait_for_timeout(1000)
        except PlaywrightError:
            return None
    return None


def _wait_user(context: BrowserContext, login_url: str, deadline: float) -> str:
    """等人在弹出的浏览器里完成登录。返回 logged_in / closed / timeout。"""
    stable = 0
    while time.monotonic() < deadline:
        try:
            page = _active_page(context)
            if page is None:
                return "closed"
            stable = stable + 1 if not looks_logged_out(page, login_url) else 0
            if stable >= STABLE_SECONDS:
                return "logged_in"
            page.wait_for_timeout(1000)
        except PlaywrightError:
            return "closed"
    return "timeout"


def login_headless(session: "BrowserSession", wallet: WalletConfig, creds: dict[str, str]) -> WebResult:
    """后台用保存的账密登录一次，登录成功后读余额。"""
    try:
        context, page, capture = session.open_page(wallet, visible=False)
    except PlaywrightError as exc:
        return WebResult(wallet.id, "error", f"浏览器启动失败（{exc.__class__.__name__}）")
    try:
        error = session.goto(page, wallet.login_url)
        if error:
            return WebResult(wallet.id, "error", error)
        page.wait_for_timeout(2000)
        if looks_logged_out(page, wallet.login_url):
            auto_fill(page, wallet, creds["username"], creds["password"])
            if _wait_logged_in(context, wallet.login_url, AUTO_LOGIN_WAIT) is None:
                if needs_verification(page):
                    return WebResult(wallet.id, "need_verification", "登录需要验证")
                return WebResult(wallet.id, "login_failed", "自动登录没成功：账号密码不对，或登录页需要人工操作")
        return session.read_in_context(wallet, context, page, capture)
    finally:
        context.close()


def _login_in_normal_chrome(
    session: "BrowserSession", login: "LoginBrowser", wallet: WalletConfig, wait_seconds: float,
    on_status: StatusCallback,
) -> WebResult:
    """像平时一样打开 Chrome 让人登录。人登录完、关掉窗口后，再用自动化方式打开同一个配置，读出登录状态。

    这样登录窗口不是自动化浏览器，Google 等账号服务不会拒绝登录；Chrome 记住的密码和插件也都能用。
    """
    if not login.open_normal(wallet.login_url):
        return WebResult(wallet.id, "error", "没能打开 Chrome。请确认本机安装了 Chrome，或者改用「填写账号」")
    on_status(wallet.id, "waiting_verification", "已打开 Chrome。请在这个窗口里登录；登录完成后把这个 Chrome 窗口关掉，看板会自动继续")
    if not login.wait_closed(wait_seconds):
        return WebResult(wallet.id, "login_failed", "等待登录超时。登录并关闭 Chrome 窗口后，点「登录」再试一次")
    time.sleep(1.5)  # Chrome 退出后要过一会儿才完全放开这个配置
    try:
        context, page, capture = login.open(wallet)
    except RuntimeError as exc:
        return WebResult(wallet.id, "error", str(exc))
    except PlaywrightError as exc:
        return WebResult(wallet.id, "error", f"读取登录状态时浏览器打不开（{exc.__class__.__name__}）")
    try:
        error = session.goto(page, wallet.login_url)
        if error:
            return WebResult(wallet.id, "error", error)
        page.wait_for_timeout(SETTLE_MS)
        if looks_logged_out(page, wallet.login_url):
            return WebResult(wallet.id, "login_failed", "Chrome 窗口关闭时还没有登录成功。点「登录」再试一次")
        session.store.set_session(wallet.id, state_for_site(context.storage_state(), wallet.login_url))
        reading = session.extract(wallet, capture, page)
    finally:
        login.close()
    if reading is None:
        return WebResult(wallet.id, "not_found", "登录成功了，但页面上没找到剩余额度")
    return WebResult(wallet.id, "ok", reading=reading)


def login_visible(
    session: "BrowserSession", wallet: WalletConfig, creds: dict[str, str] | None,
    wait_seconds: float, on_status: StatusCallback,
) -> WebResult:
    """弹出可见浏览器登录。

    有保存的账号密码时先自动填表。没有时（比如这个网站用 Google 账号授权登录）直接等人在窗口里登录。
    登录成功后只保存登录状态；没有填过账号密码的网站，程序里不会存它的密码。
    """
    login = session.login_browser()
    if login.normal_available() and not creds:  # 没有保存账号密码：像平时一样打开 Chrome，由人登录
        return _login_in_normal_chrome(session, login, wallet, wait_seconds, on_status)
    try:
        context, page, capture = login.open(wallet)
    except RuntimeError as exc:  # 登录窗口打不开的原因已经写成看得懂的说明
        return WebResult(wallet.id, "error", str(exc))
    except PlaywrightError as exc:
        return WebResult(wallet.id, "error", f"浏览器启动失败（{exc.__class__.__name__}）")
    try:
        error = session.goto(page, wallet.login_url)
        if error:
            return WebResult(wallet.id, "error", error)
        page.wait_for_timeout(2000)
        if looks_logged_out(page, wallet.login_url):
            if creds:
                auto_fill(page, wallet, creds["username"], creds["password"])
                _wait_logged_in(context, wallet.login_url, AUTO_LOGIN_WAIT + 2)  # 自动登录没完成就接着等人
            on_status(wallet.id, "waiting_verification", "请在弹出的浏览器里登录或完成验证（可以用第三方账号授权），完成后窗口会自动关闭")
            outcome = _wait_user(context, wallet.login_url, time.monotonic() + wait_seconds)
            if outcome == "closed":
                return WebResult(wallet.id, "login_failed", "登录窗口被关闭，没有完成登录；点「登录」再试一次")
            if outcome == "timeout":
                return WebResult(wallet.id, "login_failed", "等待登录超时，浏览器已关闭；点「登录」再试一次")
        active = _active_page(context)
        if active is None:
            return WebResult(wallet.id, "login_failed", "登录窗口被关闭，没有完成登录；点「登录」再试一次")
        try:
            session.store.set_session(wallet.id, state_for_site(context.storage_state(), wallet.login_url))
        except PlaywrightError:
            return WebResult(wallet.id, "login_failed", "没能保存登录态，请重新登录")
        error = session.goto(active, wallet.login_url)
        if error:
            return WebResult(wallet.id, "error", error)
        active.wait_for_timeout(SETTLE_MS)
        if looks_logged_out(active, wallet.login_url):
            return WebResult(wallet.id, "login_failed", "登录没有完成，请重新登录")
        reading = session.extract(wallet, capture, active)
        if reading is None:
            return WebResult(wallet.id, "not_found", "没找到周额度" if wallet.weekly else "页面上没找到剩余额度")
        session.store.set_session(wallet.id, state_for_site(context.storage_state(), wallet.login_url))
        return WebResult(wallet.id, "ok", reading=reading)
    finally:
        login.close()
