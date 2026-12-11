"""用保存的登录态读一个网站的模型名单。由 BrowserSession.read_models 调用，和读余额共用登录状态。

顺序：配置里指定的字段路径 → 页面自己请求到的模型接口 → 配置里指定的页面元素 → 页面文字。
都读不到就返回空，由调用方如实写「这次没读到模型」。
"""

from __future__ import annotations

from playwright.sync_api import Error as PlaywrightError, Page

from .browser_pages import JsonCapture, looks_logged_out
from .browser_session import SETTLE_MS, BrowserSession
from .config import WalletConfig
from .model_extract import extract_models, extract_models_from_text
from .model_result import ModelListResult
from .web_dom import CHUNK_JS
from .web_extract import resolve_path

MODEL_URL_PATTERNS = ("model",)  # 页面请求的地址里有 model 的，才可能是模型名单


def _from_path(payloads: list[tuple[str, object]], path: str) -> list[str]:
    for _url, payload in payloads:
        value = resolve_path(payload, path)
        if isinstance(value, list):
            found = extract_models({"models": value})
            if found:
                return found
    return []


def _from_selector(page: Page, selector: str) -> list[str]:
    try:
        locator = page.locator(selector)
        if locator.count() == 0:
            return []
        return extract_models_from_text(locator.all_inner_texts())
    except PlaywrightError:
        return []


def _pick_models(wallet: WalletConfig, capture: JsonCapture, page: Page) -> tuple[list[str], str]:
    """按顺序试各种读法，返回（名单，读到哪里）。"""
    if wallet.models_json_path:
        found = _from_path(capture.payloads, wallet.models_json_path)
        if found:
            return found, "指定字段"
    for _url, payload in capture.payloads:
        found = extract_models(payload, weekly=wallet.weekly)
        if found:
            return found, "接口"
    if wallet.models_selector:
        found = _from_selector(page, wallet.models_selector)
        if found:
            return found, "页面元素"
    try:
        chunks: list[str] = page.evaluate(CHUNK_JS)
    except PlaywrightError:
        return [], ""
    return extract_models_from_text(chunks, weekly=wallet.weekly), "页面文字"


def read_models(session: BrowserSession, wallet: WalletConfig) -> ModelListResult:
    """读模型名单。没有保存的登录态时直接返回 no_session，不提交密码。"""
    saved = session.store.session(wallet.id)
    if not saved:
        return ModelListResult(wallet.id, "no_session", "登录后才能读模型名单")
    try:
        # 和读余额走同一个入口：需要带窗口的浏览器、或者要去掉旧验证 Cookie 的网站，这里同样生效
        context, page, _balance_capture = session.open_page(wallet, visible=False, session=saved)
        capture = JsonCapture(wallet, patterns=MODEL_URL_PATTERNS)
        capture.attach(page)  # 页面在上面已经打开了，要直接挂到这个页面上才收得到它的接口返回
    except PlaywrightError as exc:
        return ModelListResult(wallet.id, "error", f"浏览器启动失败（{exc.__class__.__name__}）")
    try:
        error = session.goto(page, wallet.models_url or wallet.login_url)
        if error:
            return ModelListResult(wallet.id, "error", error)
        page.wait_for_timeout(SETTLE_MS)
        if looks_logged_out(page, wallet.login_url):
            return ModelListResult(wallet.id, "no_session", "登录已失效，请重新登录")
        models, source = _pick_models(wallet, capture, page)
    finally:
        context.close()
    if not models:
        return ModelListResult(wallet.id, "not_found", "这次没读到模型")
    return ModelListResult(wallet.id, "ok", models=models, source=source)
