"""人工登录：弹出可见浏览器，让人登录或完成验证码。同一个钱包同时只开一个窗口。"""

from __future__ import annotations

import threading
from typing import Callable

from playwright.sync_api import Error as PlaywrightError

from .app_logging import get_logger
from .browser_login import login_visible
from .browser_session import BrowserSession
from .config import AppConfig, WalletConfig
from .secrets_store import SecretsStore
from .web_result import WebResult

LOG = get_logger("login")

ProgressCallback = Callable[[str, str], None]    # （钱包 id，现在进行到哪一步）
ResultCallback = Callable[[str, WebResult], None]


class LoginManager:
    def __init__(
        self, config: AppConfig, store: SecretsStore, on_progress: ProgressCallback, on_result: ResultCallback
    ) -> None:
        self._config = config
        self._store = store
        self._on_progress = on_progress
        self._on_result = on_result
        self._lock = threading.Lock()
        self._active: set[str] = set()
        self._cancelled: set[str] = set()
        self._one_window = threading.Lock()  # 登录窗口共用一个浏览器配置，一次只能开一个

    def busy(self, wallet_id: str) -> bool:
        with self._lock:
            return wallet_id in self._active

    def start(self, wallet: WalletConfig) -> str:
        """开始登录。返回空串表示已经开始，否则是没开始的原因。

        这个网站存过账号密码就先自动填表；没存过（比如用第三方账号授权登录）就等人在窗口里登录。
        """
        creds = self._store.credentials(wallet.id)
        if not self._one_window.acquire(blocking=False):  # 登录窗口共用一个浏览器配置，一次只能开一个
            return "另一个网站正在登录，等那个窗口关掉后再点"
        with self._lock:
            self._active.add(wallet.id)
            self._cancelled.discard(wallet.id)
        threading.Thread(target=self._worker, args=(wallet, creds), name=f"login-{wallet.id}", daemon=True).start()
        return ""

    def cancel(self, wallet_id: str) -> None:
        """清除账号时调用：正在进行的登录结束后不采用它的结果。"""
        with self._lock:
            self._cancelled.add(wallet_id)

    def _worker(self, wallet: WalletConfig, creds: dict[str, str] | None) -> None:
        session = BrowserSession(self._store, self._config.browser_proxy)
        wait_seconds = self._config.verification_wait_minutes * 60
        try:
            result = login_visible(session, wallet, creds, wait_seconds, self._progress)
        except PlaywrightError as exc:
            LOG.error("%s：登录过程出错（%s）", wallet.id, exc.__class__.__name__)
            result = WebResult(wallet.id, "error", f"登录过程出错（{exc.__class__.__name__}）")
        except Exception:
            LOG.exception("%s：登录过程出现没预料到的错误", wallet.id)
            result = WebResult(wallet.id, "error", "登录过程出错，详情见日志")
        finally:
            session.close()
            self._one_window.release()
            with self._lock:
                self._active.discard(wallet.id)
                dropped = wallet.id in self._cancelled
                self._cancelled.discard(wallet.id)
        if dropped:
            self._store.forget(wallet.id)  # 等待期间账号被清除了，把这次登录留下的登录态也清掉
        else:
            self._on_result(wallet.id, result)

    def _progress(self, wallet_id: str, _status: str, message: str) -> None:
        self._on_progress(wallet_id, message)
