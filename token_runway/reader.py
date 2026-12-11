"""一次刷新共用的后台浏览器。没用到时不启动，刷新结束时关掉。"""

from __future__ import annotations

from typing import Protocol

from .config import WalletConfig
from .secrets_store import SecretsStore
from .web_result import WebResult


class Reader(Protocol):
    """读一个网页钱包。测试里用假的实现代替。"""

    def read(self, wallet: WalletConfig) -> WebResult: ...

    def close(self) -> None: ...


class BatchReader:
    def __init__(self, store: SecretsStore, proxy: str = "") -> None:
        self._store = store
        self._proxy = proxy
        self._session = None

    def read(self, wallet: WalletConfig) -> WebResult:
        if self._session is None:
            from .browser_session import BrowserSession  # 用到时才加载浏览器
            self._session = BrowserSession(self._store, self._proxy)
        return self._session.read(wallet)

    def close(self) -> None:
        if self._session is not None:
            self._session.close()
            self._session = None
