"""看板窗口：用系统自带的 WebView2 显示 ui 目录下的页面。

窗口线程只负责显示；读取和定时都在 BoardService 的后台线程里。
界面调用方法出错时，这里先把异常转成 { ok, error } 再交给界面。
"""

from __future__ import annotations

import json
import traceback
from pathlib import Path
from typing import Any, Callable

import webview

from .app_logging import get_logger, setup as setup_logging
from .board import BoardService
from .config import load_config
from .notifier import Notifier
from .secrets_store import SecretsError, SecretsStore
from .snapshots import SnapshotStore

LOG = get_logger("window")
UI_FILE = Path(__file__).resolve().parent / "ui" / "index.html"


class Bridge:
    """界面通过 window.pywebview.api 调用的方法。每个方法都马上返回，不等浏览器。"""

    def __init__(self, service: BoardService) -> None:
        self._service = service

    def get_state(self) -> dict[str, Any]:
        return self._service.state()

    def refresh_now(self) -> dict[str, Any]:
        self._service.refresh_now()
        return {"ok": True}

    def set_desk_url(self, url: str) -> dict[str, Any]:
        return self._do(self._service.set_desk_url, url)

    def save_and_login(self, wallet_id: str, username: str, password: str) -> dict[str, Any]:
        return self._do(self._service.save_and_login, wallet_id, username, password)

    def start_login(self, wallet_id: str) -> dict[str, Any]:
        return self._do(self._service.start_login, wallet_id)

    def forget(self, wallet_id: str) -> dict[str, Any]:
        return self._do(self._service.forget, wallet_id)

    @staticmethod
    def _do(action: Callable[..., object], *args: Any) -> dict[str, Any]:
        """执行界面请求的操作。出错时只把原因交给界面，不带密码和用量台地址。"""
        try:
            action(*args)
        except (ValueError, RuntimeError, SecretsError) as exc:
            return {"ok": False, "error": str(exc)}
        except Exception:
            LOG.error("操作没有完成：\n%s", traceback.format_exc())
            return {"ok": False, "error": "这个操作没有完成，详情见日志"}
        return {"ok": True}


def push(window: webview.Window, service: BoardService) -> None:
    """把最新状态交给界面重画。窗口还没加载完时这次推送会出错，界面加载后会自己来取。"""
    try:
        payload = json.dumps(service.state(), ensure_ascii=True)
        window.evaluate_js(f"window.tokenRunway && window.tokenRunway.update({payload})")
    except Exception:
        LOG.debug("界面还没准备好，这次更新先不推", exc_info=True)


def main() -> None:
    setup_logging()
    service = BoardService(load_config(), SecretsStore(), SnapshotStore())
    window = webview.create_window(
        "额度看板", url=str(UI_FILE), js_api=Bridge(service), width=960, height=820,
        min_size=(560, 420), background_color="#06080D", text_select=True,
    )
    notifier = Notifier(lambda: push(window, service))
    service.on_change = notifier.notify
    service.start()
    try:
        webview.start(notifier.start)  # 窗口开始运行后才推送状态
    finally:
        notifier.stop()
        service.stop()
        LOG.info("看板已关闭")
