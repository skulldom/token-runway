"""一个线程一套 Playwright。负责后台读余额；登录流程在 browser_login 里。

同一个 Playwright 对象不能在两个线程里用，所以每个线程各开一套，用完 close()。
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from playwright.sync_api import Browser, BrowserContext, Error as PlaywrightError, Page, Playwright
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, sync_playwright

if TYPE_CHECKING:  # 只在类型标注里用到，不产生运行时的相互导入
    from .login_browser import LoginBrowser
    from .model_result import ModelListResult

from .app_logging import get_logger
from .browser_login import login_headless
from .browser_pages import JsonCapture, looks_logged_out
from .config import WalletConfig
from .secrets_store import SecretsStore
from .web_dom import CHUNK_JS, extract_from_text
from .web_extract import Reading, extract_by_paths, extract_from_payloads
from .web_result import WebResult
from .web_selectors import extract_by_selectors

LOG = get_logger("browser")
NAV_TIMEOUT = 30_000   # 打开页面的最长等待（毫秒）
IDLE_TIMEOUT = 15_000  # 等页面请求空闲
SETTLE_MS = 1500       # 空闲后再等一会儿，慢一点的余额请求才到


class BrowserSession:
    def __init__(
        self, store: SecretsStore, proxy: str = "", profile_dir: Path | None = None, use_chrome: bool = True,
        chrome_exe: Path | None = None,
    ) -> None:
        self.store = store
        self._proxy = {"server": proxy} if proxy else None  # 访问网页账号要走代理时才设
        self._playwright: Playwright | None = None
        self._browsers: dict[bool, Browser] = {}
        self._profile_dir = profile_dir  # 登录窗口用的浏览器配置目录；不传就用看板自己的
        self._use_chrome = use_chrome    # 登录窗口用本机安装的 Chrome；测试里关掉，改用自带的浏览器
        self._chrome_exe = chrome_exe    # 本机 Chrome 的位置；测试里传一个不存在的路径，走原来的登录窗口
        self._login_browser = None

    def _get_playwright(self) -> Playwright:
        if self._playwright is None:
            self._playwright = sync_playwright().start()
        return self._playwright

    def login_browser(self) -> "LoginBrowser":
        """登录用的浏览器：本机 Chrome 加看板专用的配置目录。"""
        from .login_browser import LoginBrowser, profile_dir  # 用到时才加载，避免两个文件互相导入

        if self._login_browser is None:
            self._login_browser = LoginBrowser(
                self._get_playwright, self._profile_dir or profile_dir(), self._proxy, self._use_chrome,
                chrome_exe=self._chrome_exe,
            )
        return self._login_browser

    # 「可见」的三种情况：后台（没有窗口）；弹到眼前的窗口（登录时用）；有窗口但放在屏幕外面
    BACKGROUND, WINDOW, OFFSCREEN = "background", "window", "offscreen"

    def _browser(self, mode: str) -> Browser:
        if mode not in self._browsers:
            playwright = self._get_playwright()
            if mode == self.BACKGROUND:
                self._browsers[mode] = playwright.chromium.launch(headless=True, proxy=self._proxy)
            else:  # 带窗口的浏览器：有的网站只放行这种。放在屏幕外面，登录窗口才会出现在眼前
                self._browsers[mode] = playwright.chromium.launch(
                    headless=False, proxy=self._proxy,
                    args=["--window-position=-32000,-32000", "--window-size=1280,900"]
                    if mode == self.OFFSCREEN else [],
                )
        return self._browsers[mode]

    @staticmethod
    def _drop_verification_cookies(session: dict | None) -> dict | None:
        """去掉 Cloudflare 的验证 Cookie（cf_clearance、__cf_bm、_cfuvid 这类）。"""
        if not session:
            return session
        kept = [c for c in session.get("cookies", [])
                if not str(c.get("name", "")).lower().startswith(("cf_", "__cf", "_cf"))]
        return {**session, "cookies": kept}

    def open_page(
        self, wallet: WalletConfig, visible: bool | str = False, session: dict | None = None
    ) -> tuple[BrowserContext, Page, JsonCapture]:
        """开一个干净的浏览器环境和一个页面。session 是之前保存的登录态。

        visible：False 是后台浏览器；True 是弹到眼前的窗口；OFFSCREEN 是放在屏幕外面的窗口。
        """
        mode = visible if isinstance(visible, str) else (self.WINDOW if visible else self.BACKGROUND)
        if wallet.needs_window and mode == self.BACKGROUND:
            mode = self.OFFSCREEN  # 这个网站的后台浏览器会被拦，改用屏幕外的窗口
        browser = self._browser(mode)
        options: dict[str, Any] = {"viewport": {"width": 1280, "height": 860}}
        if session:
            options["storage_state"] = self._drop_verification_cookies(session) if wallet.drop_verification_cookies else session
        context = browser.new_context(**options)
        capture = JsonCapture(wallet)
        context.on("page", capture.attach)
        return context, context.new_page(), capture

    def goto(self, page: Page, url: str) -> str | None:
        """打开页面。返回错误说明；没报错返回 None。"""
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=NAV_TIMEOUT)
            page.wait_for_load_state("networkidle", timeout=IDLE_TIMEOUT)
        except PlaywrightTimeoutError:
            pass  # 等不到空闲不算错，有些页面一直有请求
        except PlaywrightError as exc:
            return f"打不开页面（{exc.__class__.__name__}）"
        return None

    def extract(self, wallet: WalletConfig, capture: JsonCapture, page: Page) -> Reading | None:
        """先看页面请求到的余额接口，再看配置里指定的页面元素，最后看页面文字。"""
        if wallet.json_paths:
            reading = next((found for _url, payload in capture.payloads
                            if (found := extract_by_paths(payload, wallet.json_paths)) is not None), None)
        else:
            reading = extract_from_payloads(capture.payloads, weekly=wallet.weekly)
        if reading is None and wallet.dom_selectors:
            reading = extract_by_selectors(page, wallet.dom_selectors)
        if reading is not None and reading.unit is not None:
            return reading
        try:
            chunks: list[str] = page.evaluate(CHUNK_JS)
        except PlaywrightError:
            return reading  # 页面文字读不了：已经读到的数字照用
        on_page = extract_from_text(chunks, weekly=wallet.weekly)
        if reading is None:
            return on_page
        if on_page is not None and reading.unit is None:
            reading.unit = on_page.unit  # 接口里没写单位：按页面上的货币符号来（$ 就是美元）
        return reading

    def read_in_context(
        self, wallet: WalletConfig, context: BrowserContext, page: Page, capture: JsonCapture
    ) -> WebResult:
        """在已经登录的环境里打开余额页读一次，并保存最新登录态。"""
        error = self.goto(page, wallet.login_url)
        if error:
            return WebResult(wallet.id, "error", error)
        page.wait_for_timeout(SETTLE_MS)
        if looks_logged_out(page, wallet.login_url):
            return WebResult(wallet.id, "session_expired", "登录态已失效")
        reading = self.extract(wallet, capture, page)
        if reading is None:
            if capture.skipped:  # 写进日志：读不到余额时，对照这份清单就知道该给 xhr_url_patterns 补哪个关键词
                shown = "、".join(capture.skipped[:15]) + (f" 等 {len(capture.skipped)} 个" if len(capture.skipped) > 15 else "")
                LOG.info("%s：没找到余额。页面还请求过这些接口，地址里没有余额关键词所以没收集：%s", wallet.id, shown)
            return WebResult(wallet.id, "not_found", "没找到周额度" if wallet.weekly else "页面上没找到剩余额度")
        self.store.set_session(wallet.id, context.storage_state())
        return WebResult(wallet.id, "ok", reading=reading)

    def read(self, wallet: WalletConfig) -> WebResult:
        """用保存的登录态读余额。登录态没了就用保存的账密再登录一次。"""
        saved = self.store.session(wallet.id)
        creds = self.store.credentials(wallet.id)
        if saved is None:
            if creds is None:
                return WebResult(wallet.id, "need_credentials", "还没填账号")
            return login_headless(self, wallet, creds)
        try:
            context, page, capture = self.open_page(wallet, visible=False, session=saved)
        except PlaywrightError as exc:
            LOG.warning("%s：保存的登录态读不了（%s）", wallet.id, exc.__class__.__name__)
            return WebResult(wallet.id, "error", "保存的登录态读不了，请重新登录")
        try:
            result = self.read_in_context(wallet, context, page, capture)
        finally:
            context.close()
        if result.status != "session_expired":
            return result
        if creds is None:
            return WebResult(wallet.id, "session_expired", "登录态已失效，请重新登录")
        return login_headless(self, wallet, creds)

    def read_models(self, wallet: WalletConfig) -> "ModelListResult":
        """用保存的登录态读模型名单。具体做法在 browser_models 里。"""
        from .browser_models import read_models  # 那个文件要用到这里的类型和常量，所以用到时才加载
        return read_models(self, wallet)

    def close(self) -> None:
        for browser in self._browsers.values():
            try:
                browser.close()
            except PlaywrightError as exc:
                LOG.warning("关闭浏览器时出错：%s", exc.__class__.__name__)
        self._browsers.clear()
        if self._login_browser is not None:
            self._login_browser.close()
            self._login_browser = None
        if self._playwright is not None:
            self._playwright.stop()
            self._playwright = None
