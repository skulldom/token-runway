"""启动文件测试：双击 run.pyw 打不开时，要把原因弹窗告诉使用者；启动看板.cmd 要能被 Windows 正确读取。"""

from __future__ import annotations

import ctypes
import importlib.machinery
import importlib.util
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
RUN_PYW = ROOT / "run.pyw"
START_CMD = ROOT / "启动看板.cmd"


class Recorder:
    """把弹出的提示框和「打开看板」这个动作记下来，测试里不真的弹窗、不开窗口。"""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.dialogs: list[str] = []
        self.started = 0
        user32 = types.SimpleNamespace(MessageBoxW=lambda _hwnd, text, _title, _flags: self.dialogs.append(text))
        monkeypatch.setattr(ctypes, "windll", types.SimpleNamespace(user32=user32), raising=False)
        board = types.ModuleType("token_runway.window")
        board.main = self._start
        monkeypatch.setitem(sys.modules, "token_runway.window", board)

    def _start(self) -> None:
        self.started += 1


def _double_click() -> None:
    """像双击一样把 run.pyw 当作主程序运行一遍。"""
    loader = importlib.machinery.SourceFileLoader("run_pyw_under_test", str(RUN_PYW))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)


def test_run_pyw_starts_the_board(monkeypatch: pytest.MonkeyPatch):
    recorder = Recorder(monkeypatch)
    _double_click()
    assert recorder.started == 1
    assert recorder.dialogs == []


def test_an_old_python_tells_the_user_to_use_the_cmd_file(monkeypatch: pytest.MonkeyPatch):
    # 有的电脑把 .pyw 关联给了 Python 2.7：双击后没有任何反应。现在要弹窗说明原因，并指出改用哪个文件
    recorder = Recorder(monkeypatch)
    monkeypatch.setattr(sys, "version_info", (2, 7, 18, "final", 0))
    with pytest.raises(SystemExit) as stopped:
        _double_click()
    assert stopped.value.code == 1
    assert recorder.started == 0
    assert len(recorder.dialogs) == 1
    assert "Python 2.7" in recorder.dialogs[0]
    assert "启动看板.cmd" in recorder.dialogs[0]


def test_a_missing_component_is_shown_in_a_dialog(monkeypatch: pytest.MonkeyPatch):
    # 还没安装运行需要的组件：pythonw 没有命令行窗口，不弹窗就看不到报错
    recorder = Recorder(monkeypatch)
    monkeypatch.setitem(sys.modules, "token_runway.window", None)
    with pytest.raises(SystemExit) as stopped:
        _double_click()
    assert stopped.value.code == 1
    assert recorder.started == 0
    assert len(recorder.dialogs) == 1
    assert "缺少运行需要的组件" in recorder.dialogs[0]


def test_start_cmd_uses_windows_line_endings_and_has_no_bom():
    # 批处理文件如果是 LF 换行，if (...) 这类多行写法会被读错；带 BOM 时第一行命令会出错
    data = START_CMD.read_bytes()
    assert data.count(b"\n") == data.count(b"\r\n") > 0
    assert not data.startswith(b"\xef\xbb\xbf")
    assert b"pythonw" in data and b"run.pyw" in data
