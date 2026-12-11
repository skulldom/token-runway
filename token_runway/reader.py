"""一次刷新共用的后台浏览器。没用到时不启动，刷新结束时关掉。"""

from __future__ import annotations

from typing import TYPE_CHECKING, Callable, Protocol

import time

from .config import WalletConfig
from .secrets_store import SecretsStore
from .grok_local import read_weekly_left_from_cli
from .web_extract import Reading
from .web_result import WebResult

if TYPE_CHECKING:
    from .model_result import ModelListResult


class Reader(Protocol):
    """读一个网页钱包的余额和模型名单。测试里用假的实现代替。"""

    def read(self, wallet: WalletConfig) -> WebResult: ...

    def read_models(self, wallet: WalletConfig) -> "ModelListResult": ...

    def close(self) -> None: ...


class BatchReader:
    GROK_CLI_CACHE_SECONDS = 3600  # 启动一次 Grok Build 要十几秒，读到的结果用一个小时

    def __init__(self, store: SecretsStore, proxy: str = "", grok_cli: bool = False,
                 weekly_reader: Callable[[], float | None] = read_weekly_left_from_cli) -> None:
        self._store = store
        self._proxy = proxy
        self._session = None
        self._grok_cli = grok_cli      # Grok 没有做网页登录时，从本机 Grok Build 读本周额度
        self._weekly_reader = weekly_reader
        self._grok_cache: tuple[float, WebResult] | None = None

    def _browser(self):
        if self._session is None:
            from .browser_session import BrowserSession  # 用到时才加载浏览器
            self._session = BrowserSession(self._store, self._proxy)
        return self._session

    def read(self, wallet: WalletConfig) -> WebResult:
        if wallet.id == "grok" and self._grok_cli and not (
            self._store.session("grok") or self._store.credentials("grok")
        ):
            return self._read_grok_cli()
        return self._browser().read(wallet)

    def _read_grok_cli(self) -> WebResult:
        """用本机 Grok Build 自己的登录读本周额度，不需要网页登录。"""
        if self._grok_cache and time.monotonic() - self._grok_cache[0] < self.GROK_CLI_CACHE_SECONDS:
            return self._grok_cache[1]
        left = self._weekly_reader()
        if left is None:
            result = WebResult("grok", "not_found", "没能从本机 Grok Build 读到本周额度。也可以点「用浏览器登录」，在网页上读取")
        else:
            result = WebResult("grok", "ok", reading=Reading(
                remaining=left, used=100 - left, total=100, unit="%", path="Grok Build",
            ))
        self._grok_cache = (time.monotonic(), result)
        return result

    def read_models(self, wallet: WalletConfig) -> "ModelListResult":
        return self._browser().read_models(wallet)

    def close(self) -> None:
        if self._session is not None:
            self._session.close()
            self._session = None
