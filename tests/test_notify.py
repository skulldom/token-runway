"""通知过程的测试：用假的托盘图标和定时器，不发真的通知。"""

from __future__ import annotations

from token_runway import notify


class FakeIcon:
    def __init__(self) -> None:
        self.visible = True
        self.disposed = False

    def Dispose(self) -> None:  # noqa: N802 —— 和系统组件的方法名保持一致
        self.disposed = True


class FakeTimer:
    def __init__(self) -> None:
        self.stopped = False
        self.disposed = False

    def Stop(self) -> None:  # noqa: N802
        self.stopped = True

    def Dispose(self) -> None:  # noqa: N802
        self.disposed = True


def make(on_click=None, seconds=12):
    clock = {"now": 100.0}
    icon, timer = FakeIcon(), FakeTimer()
    toast = notify.Toast(icon, timer, on_click, show_seconds=seconds, clock=lambda: clock["now"])
    return toast, icon, timer, clock


def test_click_runs_the_callback_and_cleans_up():
    calls = []
    toast, icon, timer, _clock = make(lambda: calls.append("打开看板"))
    toast.clicked(None, None)
    toast.tick(None, None)
    assert calls == ["打开看板"]
    assert icon.disposed and timer.stopped and timer.disposed


def test_click_alone_does_nothing_until_the_window_thread_wakes():
    calls = []
    toast, icon, _timer, _clock = make(lambda: calls.append("打开看板"))
    toast.clicked(None, None)
    assert calls == [] and not icon.disposed  # 点击只做记号，收尾都在窗口线程里做


def test_notification_closes_by_itself_after_its_time():
    calls = []
    toast, icon, _timer, clock = make(lambda: calls.append("打开看板"))
    clock["now"] += 5
    toast.tick(None, None)
    assert not icon.disposed  # 还没到时间，继续显示
    clock["now"] += 10
    toast.tick(None, None)
    assert icon.disposed and calls == []


def test_closing_twice_runs_the_callback_only_once():
    calls = []
    toast, icon, _timer, _clock = make(lambda: calls.append("打开看板"))
    toast.clicked(None, None)
    toast.close()
    toast.close()
    assert calls == ["打开看板"]


def test_show_time_is_in_milliseconds():
    toast, _icon, _timer, _clock = make(seconds=12)
    assert toast.show_ms() == 12000
