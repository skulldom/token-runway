# -*- coding: utf-8 -*-
"""双击这个文件打开额度看板（不显示命令行窗口）。

有的电脑把 .pyw 文件关联给了很旧的 Python（比如 2.7），双击时实际是旧版在运行这个文件。
所以这里只用旧版也能读懂的写法，版本不对时弹窗说明原因：pythonw 没有命令行窗口，不弹窗就什么都看不到。
"""

import sys


def _alert(text):
    """弹一个提示框，让人看到打不开的原因。"""
    import ctypes
    ctypes.windll.user32.MessageBoxW(None, text, u"额度看板", 0x10)


def _too_old(version):
    return version[0] < 3


if _too_old(sys.version_info):
    _alert(
        u"额度看板打不开：这台电脑把 .pyw 文件关联给了 Python %d.%d，这个版本太旧了。\n\n"
        u"请改为双击同一个文件夹里的「启动看板.cmd」。" % (sys.version_info[0], sys.version_info[1])
    )
    sys.exit(1)

try:
    from token_runway.window import main
except ImportError as exc:
    _alert(
        u"额度看板打不开：缺少运行需要的组件（%s）。\n\n"
        u"请先按 README 里「安装和运行」的步骤安装一次，再重新打开。" % exc
    )
    sys.exit(1)

main()
