"""登录用的浏览器：本机安装的 Chrome，加上看板专用的一个配置目录。

这个配置目录会一直保留，所以在登录窗口里做过的事下次还在：登录过的账号、保存的密码、装过的插件
（比如二次验证器）各做一次就行。它和平时的 Chrome 互不影响，不需要退出平时的 Chrome。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from playwright.sync_api import BrowserContext, Error as PlaywrightError, Page, Playwright

from .app_logging import get_logger
from .browser_pages import JsonCapture
from .config import WalletConfig

LOG = get_logger("login")
PROFILE_DIRNAME = "browser-profile"


def profile_dir() -> Path:
    from . import paths

    return paths.user_data_dir() / PROFILE_DIRNAME


def state_for_site(state: dict, url: str) -> dict:
    """只留下这个网站自己的登录信息。

    登录窗口里可能还登录过别的账号（比如用 Google 授权时登录了 Google），那些不带进看板。
    """
    parts = (urlsplit(url).hostname or "").lower().split(".")
    mine = {".".join(parts[index:]) for index in range(len(parts))}

    def belongs(domain: str) -> bool:
        name = domain.lstrip(".").lower()
        return name in mine or any(name.endswith(f".{parent}") for parent in mine)

    cookies = [cookie for cookie in state.get("cookies", []) if belongs(str(cookie.get("domain", "")))]
    origins = [origin for origin in state.get("origins", [])
               if belongs(urlsplit(str(origin.get("origin", ""))).hostname or "")]
    return {**state, "cookies": cookies, "origins": origins}


class LoginBrowser:
    def __init__(
        self, playwright: Callable[[], Playwright], directory: Path, proxy: dict[str, str] | None, use_chrome: bool = True
    ) -> None:
        self._playwright = playwright
        self._directory = directory
        self._proxy = proxy
        self._use_chrome = use_chrome
        self._context: BrowserContext | None = None

    def open(self, wallet: WalletConfig) -> tuple[BrowserContext, Page, JsonCapture]:
        """打开登录窗口和一个新标签页。"""
        if self._context is None:
            self._directory.mkdir(parents=True, exist_ok=True)
            options: dict[str, Any] = {
                "user_data_dir": str(self._directory), "headless": False, "no_viewport": True,
                "args": ["--start-maximized"],
            }
            if self._proxy:
                options["proxy"] = self._proxy
            try:
                if self._use_chrome:
                    self._context = self._playwright().chromium.launch_persistent_context(channel="chrome", **options)
                else:
                    self._context = self._playwright().chromium.launch_persistent_context(**options)
            except PlaywrightError as exc:
                LOG.error("登录窗口打不开（%s）", exc.__class__.__name__)
                raise RuntimeError("登录窗口打不开。看板的专用浏览器配置可能正被占用，请关掉之前留下的登录窗口再试") from None
        capture = JsonCapture(wallet)
        self._context.on("page", capture.attach)  # 登录过程中新打开的标签页（比如授权页）也要收集
        page = self._context.new_page()
        capture.attach(page)
        return self._context, page, capture

    def close(self) -> None:
        """关掉登录窗口。配置目录会留下来，下次登录接着用。"""
        if self._context is not None:
            try:
                self._context.close()
            except PlaywrightError as exc:
                LOG.info("关闭登录窗口时出错（%s）", exc.__class__.__name__)
            self._context = None
