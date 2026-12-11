"""状态变化的通知：把紧挨着的几次变化合成一次，并且总在单独的线程里通知界面。

界面线程正在等程序返回的时候不能反过来让界面刷新（会互相卡住），
所以不管是谁改了状态，通知都交给这里的一个线程去做。
"""

from __future__ import annotations

import threading
import time
from typing import Callable

from .app_logging import get_logger

LOG = get_logger("notify")


class Notifier:
    def __init__(self, callback: Callable[[], None], coalesce_seconds: float = 0.05) -> None:
        self._callback = callback
        self._delay = coalesce_seconds
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="notify", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def notify(self) -> None:
        """状态变了。通知稍后会送达，中间的多次变化只通知最后一次。"""
        self._wake.set()

    def _run(self) -> None:
        while True:
            self._wake.wait()
            self._wake.clear()
            if self._stop.is_set():
                return
            if self._delay:
                time.sleep(self._delay)  # 等一小会儿，把紧挨着的变化合成一次
            try:
                self._callback()
            except Exception:
                LOG.exception("通知界面时出错")
