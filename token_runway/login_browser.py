"""登录用的浏览器：本机安装的 Chrome，加上看板专用的一个配置目录。

这个配置目录会一直保留，所以在登录窗口里做过的事下次还在：登录过的账号、保存的密码、装过的插件
（比如二次验证器）各做一次就行。它和平时的 Chrome 互不影响，不需要退出平时的 Chrome。

登录窗口是像平时双击图标那样打开的，不是由自动化工具启动：Google 等账号服务会拒绝在自动化
浏览器里登录，提示「此浏览器或应用可能不安全」。人登录完、关掉这个窗口之后，程序才用自动化方式
打开同一个配置，只为把登录状态读出来（这一步不涉及登录），读完马上关闭。
"""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from playwright.sync_api import BrowserContext, Error as PlaywrightError, Page, Playwright

from .app_logging import get_logger
from .browser_pages import JsonCapture
from .config import WalletConfig

LOG = get_logger("login")
PROFILE_DIRNAME = "browser-profile"
CHROME_FILES = ("Google\\Chrome\\Application\\chrome.exe",)  # 相对安装目录的路径

def profile_dir() -> Path:
    from . import paths

    return paths.user_data_dir() / PROFILE_DIRNAME


def find_chrome() -> Path | None:
    """本机安装的 Chrome 在哪里。没装返回 None。"""
    folders = [os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), os.environ.get("LocalAppData")]
    for folder in folders:
        if folder:
            candidate = Path(folder) / "Google" / "Chrome" / "Application" / "chrome.exe"
            if candidate.exists():
                return candidate
    return None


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
        self, playwright: Callable[[], Playwright], directory: Path, proxy: dict[str, str] | None,
        use_chrome: bool = True, chrome_exe: Path | None = None,
    ) -> None:
        self._playwright = playwright
        self._directory = directory
        self._proxy = proxy
        self._use_chrome = use_chrome
        self._chrome_exe = chrome_exe if chrome_exe is not None else (find_chrome() if use_chrome else None)
        self._context: BrowserContext | None = None

    # ---- 第一步：像平时一样打开 Chrome，由人登录 ----

    def normal_available(self) -> bool:
        """能不能像平时一样打开 Chrome 来登录。"""
        return self._chrome_exe is not None and self._chrome_exe.exists()

    def open_normal(self, url: str) -> bool:
        """像平时双击图标那样打开专用配置下的 Chrome，并打开登录页。"""
        if not self.normal_available():
            return False
        self._directory.mkdir(parents=True, exist_ok=True)
        command = [str(self._chrome_exe), f"--user-data-dir={self._directory}", "--no-first-run",
                   "--no-default-browser-check", url]
        if self._proxy:
            command.append(f"--proxy-server={self._proxy['server']}")
        try:
            subprocess.Popen(command, close_fds=True)  # 不等待：这个 Chrome 窗口由人来操作
        except OSError:
            LOG.exception("打开 Chrome 失败")
            return False
        return True

    def running(self) -> bool:
        """专用配置的 Chrome 窗口是否还开着。"""
        try:
            output = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "[Console]::OutputEncoding=[Text.Encoding]::UTF8; (Get-CimInstance Win32_Process "
                 "-Filter \"Name='chrome.exe'\" | ForEach-Object { $_.CommandLine }) -join \"\\n\""],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
                creationflags=subprocess.CREATE_NO_WINDOW,
            ).stdout
        except (OSError, subprocess.SubprocessError) as exc:
            LOG.warning("查不到 Chrome 窗口的状态（%s）", exc.__class__.__name__)
            return True  # 拿不准时按「还开着」处理，继续等
        return str(self._directory) in output

    def wait_closed(self, seconds: float) -> bool:
        """等专用配置的 Chrome 窗口全部关掉。关掉了返回 True，等到超时还没关返回 False。"""
        return self._wait_until(lambda: not self.running(), seconds)

    @staticmethod
    def _wait_until(done: Callable[[], bool], seconds: float) -> bool:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if done():
                return True
            time.sleep(2)
        return done()

    # ---- 第二步：人登录完之后，用自动化方式打开同一个配置，读出登录状态 ----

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
