"""Windows 通知：有模型新增或下架时发一条。点通知会把看板窗口调到前面。

用系统托盘的气泡提示实现，不需要额外安装软件，也不往注册表里写东西。
托盘图标属于窗口线程：创建、处理点击、销毁都交给窗口线程去做（通过传入的 run_on_ui）。
"""

from __future__ import annotations

import threading
import time
from typing import Callable

from .app_logging import get_logger

LOG = get_logger("notify")
SHOW_SECONDS = 12   # 通知显示多久；这段时间里点击才会被响应
START_TIMEOUT = 10  # 等通知创建好的最长时间（秒）

_live: list["Toast"] = []  # 还在显示的通知。必须有人引用着定时器，否则它可能到点前就被回收


class Toast:
    """一条显示中的通知。icon 是托盘图标，timer 是窗口线程的定时器；测试里可以传假的。"""

    def __init__(self, icon: object, timer: object, on_click: Callable[[], None] | None,
                 show_seconds: float = SHOW_SECONDS, clock: Callable[[], float] = time.monotonic) -> None:
        self._icon, self._timer, self._on_click = icon, timer, on_click
        self._show_seconds, self._clock = show_seconds, clock
        self._started = clock()
        self._clicked = False
        self._closed = False

    def show_ms(self) -> int:
        """通知显示多少毫秒。"""
        return int(self._show_seconds * 1000)

    def clicked(self, _sender: object, _args: object) -> None:
        self._clicked = True

    def tick(self, _sender: object, _args: object) -> None:
        """窗口线程每隔一小会儿调用一次：点了就收起，到时间也收起。"""
        if self._clicked or self._clock() - self._started >= self._show_seconds:
            self.close()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._timer.Stop()
            self._timer.Dispose()
            self._icon.Visible = False
            self._icon.Dispose()
        except Exception:
            LOG.debug("清理通知图标时出错", exc_info=True)
        if self in _live:
            _live.remove(self)
        if self._clicked and self._on_click is not None:
            try:
                self._on_click()
            except Exception:
                LOG.exception("处理通知点击时出错")


def available() -> bool:
    """这台电脑能不能发通知：只看需要的组件装没装，不启动任何东西。"""
    try:
        import clr  # pythonnet。看板窗口在 Windows 上本来就依赖它

        clr.AddReference("System.Windows.Forms")
        clr.AddReference("System.Drawing")
        return True
    except Exception:
        LOG.info("这台电脑发不了 Windows 通知", exc_info=True)
        return False


def notify(
    title: str, text: str, run_on_ui: Callable[[Callable[[], None]], None], on_click: Callable[[], None] | None = None
) -> bool:
    """发一条通知。True 表示通知已经显示出来；做不到时返回 False，调用方下次再试。

    run_on_ui：把一个函数交给窗口线程执行，做完才返回。
    """
    if not available():
        return False
    created = threading.Event()

    def show() -> None:
        """在窗口线程里运行：创建托盘图标并弹出通知。"""
        from System.Drawing import SystemIcons
        from System.Windows.Forms import NotifyIcon, Timer, ToolTipIcon

        icon = NotifyIcon()
        try:
            icon.Icon = SystemIcons.Information
            icon.Text = title
            icon.Visible = True
            timer = Timer()
            timer.Interval = 100  # 毫秒。窗口线程靠这个定时器一次次醒来，点击事件才会送到
            toast = Toast(icon, timer, on_click)
            icon.BalloonTipClicked += toast.clicked
            timer.Tick += toast.tick
            _live.append(toast)
            icon.ShowBalloonTip(toast.show_ms(), title, text, ToolTipIcon.Info)
            timer.Start()
        except Exception:
            icon.Dispose()  # 建到一半出错：把已经出现在托盘里的图标收掉，再把这个错误交给调用方
            raise
        created.set()

    try:
        run_on_ui(show)  # show 里出错会从这里抛出来
    except Exception:
        LOG.exception("发 Windows 通知时出错")
        return False
    if not created.wait(START_TIMEOUT):
        LOG.warning("Windows 通知没能及时显示出来")
        return False
    return True
