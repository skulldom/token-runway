"""判断本机装没装 Playwright 的 Chromium。只看安装目录，不启动浏览器。

为了拿一个路径而启动 Playwright 再马上关掉，它退出时会打印一段像报错的信息，所以不那样做。
"""

from __future__ import annotations

import os
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError


def chromium_ready() -> bool:
    root = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or os.path.join(os.environ.get("LOCALAPPDATA", ""), "ms-playwright"))
    return any(root.glob("chromium-*/*/chrome.exe"))


def missing_chromium(error: PlaywrightError) -> bool:
    """启动浏览器失败，是不是因为还没安装 Chromium。"""
    return "Executable doesn't exist" in str(error)
