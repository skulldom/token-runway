"""程序入口：打开看板窗口（系统自带的 WebView2，显示 ui 目录下的页面），并启动余额刷新和模型名单查询。

窗口线程只负责显示；读取和定时都在 BoardService 的后台线程里。
界面调用方法出错时，这里先把异常转成 { ok, error } 再交给界面。
"""

from __future__ import annotations

import json
import time
import traceback
from pathlib import Path
from typing import Any, Callable

import webview

from .app_logging import get_logger, setup as setup_logging
from .board import BoardService
from .config import load_config
from .model_store import ModelStore
from .model_watch import ModelWatcher
from .notifier import Notifier
from .notify import notify
from .reader import BatchReader
from .secrets_store import SecretsError, SecretsStore
from .snapshots import SnapshotStore
from .usage_desk import UsageProvider, fetch_snapshots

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

    def set_hide_wallets(self, hidden: bool) -> dict[str, Any]:
        self._service.set_hide_wallets(bool(hidden))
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


UI_READY_TIMEOUT = 15  # 窗口还没建好时，最多等这么久再往窗口线程里交操作


def _run_on_ui(window: webview.Window, action: Callable[[], None]) -> None:
    """把一个操作交给窗口所在的线程执行，做完才返回。系统的界面组件只能在那个线程里创建和使用。"""
    from System import Action  # pythonnet 的委托类型。看板窗口本来就依赖 pythonnet

    deadline = time.monotonic() + UI_READY_TIMEOUT
    while True:
        try:
            window.native.Invoke(Action(action))
            return
        except AttributeError:  # native 在窗口线程创建好窗口之后才有值
            if time.monotonic() >= deadline:
                raise RuntimeError("窗口还没有准备好") from None
            time.sleep(0.05)


def _read_desk(store: SecretsStore) -> list[UsageProvider]:
    """查模型名单时读一次用量台。它在内网，直连，不走代理。"""
    url = store.usage_desk_url()
    if not url:
        raise ValueError("还没有填写用量台地址")
    return fetch_snapshots(url)


def main() -> None:
    setup_logging()
    config = load_config()
    store = SecretsStore()
    models = ModelStore()
    service = BoardService(config, store, SnapshotStore(), model_store=models)
    window = webview.create_window(
        "额度看板", url=str(UI_FILE), js_api=Bridge(service), width=960, height=840,
        min_size=(560, 420), background_color="#06080D", text_select=True,
    )
    notifier = Notifier(lambda: push(window, service))
    service.on_change = notifier.notify

    def bring_to_front() -> None:
        window.show()
        window.restore()
        try:
            window.native.Activate()
        except Exception:
            LOG.debug("没能把窗口调到最前面", exc_info=True)

    # 二期：模型名单每天查一次。有新增或下架时发 Windows 通知，点通知回到这个窗口。
    watcher = ModelWatcher(
        config, models,
        reader_factory=lambda: BatchReader(store, config.browser_proxy),
        desk_reader=lambda: _read_desk(store),
        notify=lambda title, text: notify(title, text, lambda action: _run_on_ui(window, action), bring_to_front),
        on_change=service.reload_models,
    )
    service.on_login = watcher.wake
    service.on_desk_changed = watcher.check_desk_soon  # 用量台恢复读取后，马上补查那四张卡的模型信息

    def ready() -> None:
        notifier.start()
        watcher.start()

    service.start()
    try:
        webview.start(ready)  # 窗口开始运行后才推送状态、才查模型名单
    finally:
        watcher.stop()
        notifier.stop()
        service.stop()
        LOG.info("看板已关闭")
