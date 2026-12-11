"""一次刷新共用的后台浏览器。没用到时不启动，刷新结束时关掉。"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from .config import WalletConfig
from .secrets_store import SecretsStore
from .web_result import WebResult

if TYPE_CHECKING:
    from .model_result import ModelListResult


class Reader(Protocol):
    """读一个网页钱包的余额和模型名单。测试里用假的实现代替。"""

    def read(self, wallet: WalletConfig) -> WebResult: ...

    def read_models(self, wallet: WalletConfig) -> "ModelListResult": ...

    def close(self) -> None: ...


class BatchReader:
    def __init__(self, store: SecretsStore, proxy: str = "") -> None:
        self._store = store
        self._proxy = proxy
        self._session = None

    def _browser(self):
        if self._session is None:
            from .browser_session import BrowserSession  # 用到时才加载浏览器
            self._session = BrowserSession(self._store, self._proxy)
        return self._session

    def read(self, wallet: WalletConfig) -> WebResult:
        return self._browser().read(wallet)

    def read_models(self, wallet: WalletConfig) -> "ModelListResult":
        return self._browser().read_models(wallet)

    def close(self) -> None:
        if self._session is not None:
            self._session.close()
            self._session = None
