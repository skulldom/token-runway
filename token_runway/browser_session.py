"""一个线程一套 Playwright。负责后台读余额；登录流程在 browser_login 里。

同一个 Playwright 对象不能在两个线程里用，所以每个线程各开一套，用完 close()。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from playwright.sync_api import Browser, BrowserContext, Error as PlaywrightError, Page, Playwright
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, sync_playwright

if TYPE_CHECKING:  # 只在类型标注里用到，不产生运行时的相互导入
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
    def __init__(self, store: SecretsStore, proxy: str = "") -> None:
        self.store = store
        self._proxy = {"server": proxy} if proxy else None  # 访问网页账号要走代理时才设
        self._playwright: Playwright | None = None
        self._browsers: dict[bool, Browser] = {}

    def _browser(self, visible: bool) -> Browser:
        if visible not in self._browsers:
            if self._playwright is None:
                self._playwright = sync_playwright().start()
            self._browsers[visible] = self._playwright.chromium.launch(
                headless=not visible, proxy=self._proxy,
            )
        return self._browsers[visible]

    def open_page(
        self, wallet: WalletConfig, visible: bool, session: dict | None = None
    ) -> tuple[BrowserContext, Page, JsonCapture]:
        """开一个干净的浏览器环境和一个页面。session 是之前保存的登录态。"""
        browser = self._browser(visible)
        options: dict[str, Any] = {"viewport": {"width": 1280, "height": 860}}
        if session:
            options["storage_state"] = session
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
        """先看页面请求到的余额接口，再看配置的元素，最后看页面文字。"""
        if wallet.json_paths:
            for _url, payload in capture.payloads:  # 配了精确路径就只用它
                reading = extract_by_paths(payload, wallet.json_paths)
                if reading is not None:
                    return reading
        else:
            reading = extract_from_payloads(capture.payloads, weekly=wallet.weekly)
            if reading is not None:
                return reading
        if wallet.dom_selectors:
            reading = extract_by_selectors(page, wallet.dom_selectors)
            if reading is not None:
                return reading
        try:
            chunks: list[str] = page.evaluate(CHUNK_JS)
        except PlaywrightError:
            return None
        return extract_from_text(chunks, weekly=wallet.weekly)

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
        if self._playwright is not None:
            self._playwright.stop()
            self._playwright = None
