"""本机 Grok Build（grok 命令行工具，~/.grok）留下的登录信息。只读；凭据只在内存里用，不写日志、不另存。

登录一次之后，Grok Build 每次被使用时都会自动续期（一次有效期约 6 小时），所以正常使用时这里总是有效的。
看板不自己续期：续期可能换掉续期凭据，写回去的方式和 Grok Build 不一致的话，会影响已有的登录。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from .app_logging import get_logger
from .timeutil import now_local, parse_datetime

LOG = get_logger("grok")

ISSUER = "https://auth.x.ai"          # 登录信息由 xAI 的账号服务签发
XAI_API = "https://api.x.ai"          # 模型列表接口的地址


def default_auth_file() -> Path:
    return Path(os.environ.get("USERPROFILE") or Path.home()) / ".grok" / "auth.json"


def local_token(auth_file: Path | None = None) -> tuple[str | None, str]:
    """本机 Grok 的登录凭据。返回（凭据, 说明）。

    凭据为 None 且说明为空：本机没有 Grok 的登录信息，或者不是 xAI 账号登录的。
    凭据为 None 且说明不为空：有登录信息但已经过期。
    """
    path = auth_file or default_auth_file()
    if not path.exists():
        return None, ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        LOG.exception("读不了 Grok 的登录信息文件")
        return None, ""
    entries = data.values() if isinstance(data, dict) else []
    entry = next((item for item in entries if isinstance(item, dict) and isinstance(item.get("key"), str)
                  and str(item.get("oidc_issuer", "")).startswith(ISSUER)), None)
    if entry is None:
        return None, ""
    expires = parse_datetime(entry.get("expires_at"))
    if expires is not None and expires <= now_local():
        return None, "有一阵没用 Grok Build 了，它留下的登录信息已过期。下次用 Grok Build 时会自动更新，看板随后会自己读到"
    return entry["key"], ""


# ---- 本周额度：从 Grok Build 的界面上读 ----

WEEKLY_RE = re.compile(r"Weekly limit left:\s*([\d.]+)\s*%", re.IGNORECASE)
CLI_WAIT_SECONDS = 14  # 启动 Grok Build 到状态行出现大约要这么久
USAGE_WAIT_SECONDS = 8  # /usage 窗口里的进度条出现大约要这么久


def default_cli() -> Path:
    return Path(os.environ.get("USERPROFILE") or Path.home()) / ".grok" / "bin" / "grok.exe"


def clean_screen(raw: str) -> str:
    """把终端收到的内容去掉控制序列，变成能读的文字。"""
    text = re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "\n", raw)
    text = re.sub(r"\x1b\][^\x07]*\x07|\x1b[()][A-Za-z0-9]|\x1b[=>]", "", text)
    return text


@dataclass
class GrokWeekly:
    left: float            # 本周还剩百分之几
    used: float | None = None      # /usage 里显示的已用百分比
    resets_at: datetime | None = None  # /usage 里显示的下次重置时间


USAGE_RE = re.compile(
    r"Weekly limit[^\n]*\n[\s\S]{0,360}?Resets?:\s*([A-Za-z]+\s+\d{1,2}),?\s*(\d{1,2}:\d{2})[\s\S]{0,360}?(\d{1,3})\s*%",
    re.IGNORECASE,
)
# 周期重置后的样子：进度条全空，「Weekly limit (SuperGrok)」这一块只剩标题、0% 和重置时间，没有「还剩多少」
# 实测标题到重置时间隔着进度条和框线，约 320 个字符
RESET_WEEKLY_RE = re.compile(
    r"Weekly limit[^\n]*\n[\s\S]{0,420}?Resets?:\s*([A-Za-z]+\s+\d{1,2}),?\s*(\d{1,2}:\d{2})", re.IGNORECASE,
)
MONTHS = {name: index for index, name in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"], 1)}


def _reset_time(month_name: str, day: int, clock: str, now: datetime) -> datetime | None:
    month = next((number for name, number in MONTHS.items() if month_name.lower().startswith(name[:3])), None)
    hour, minute = (int(part) for part in clock.split(":"))
    if month is None:
        return None
    year = now.year
    moment = datetime(year, month, day, hour, minute, tzinfo=now.tzinfo)
    if moment < now - timedelta(days=1):  # 已经过去的日期是明年的
        moment = moment.replace(year=year + 1)
    return moment


def parse_weekly(raw: str, now: datetime | None = None) -> GrokWeekly | None:
    """从终端收到的内容里读本周额度。

    界面底部的状态行是「Weekly limit left: 8%」；/usage 窗口里还有「Resets: December 14, 11:00」和已用百分比。
    周期刚重置时状态行暂时不出现，/usage 窗口里进度条是 0%：这时还剩 100%。
    """
    text = clean_screen(raw)
    now = now or now_local()
    left = WEEKLY_RE.findall(text)
    found = USAGE_RE.search(text)
    used = resets_at = None
    if found:  # 三段依次是「December 14」「11:00」「92」
        used = float(found.group(3))
        month_name, day = found.group(1).split()
        resets_at = _reset_time(month_name, int(day), found.group(2), now)
    else:  # 用过的百分比找不到：可能是刚重置（0% 用量不会显示成数字），只有重置时间
        reset_only = RESET_WEEKLY_RE.search(text)
        if reset_only and not left:  # 状态行也没有：刚重置，还没用任何额度
            month_name, day = reset_only.group(1).split()
            resets_at = _reset_time(month_name, int(day), reset_only.group(2), now)
            used = 0.0
    if not left and used is None:
        return None
    remaining = float(left[-1]) if left else (100 - used if used is not None else None)
    if remaining is None:
        return None
    return GrokWeekly(left=remaining, used=used, resets_at=resets_at)


def read_weekly_from_cli(exe: Path | None = None, workdir: Path | None = None,
                        wait_seconds: float = CLI_WAIT_SECONDS) -> "GrokWeekly | None":
    """在后台的一个隐藏终端里启动一次 Grok Build，读它界面上的「本周额度还剩多少」，然后退出。

    用的是 Grok Build 自己的登录，不需要网页登录。它只在后台开一个终端，不会在屏幕上显示出来。
    """
    try:
        from winpty import PtyProcess
    except ImportError:
        LOG.info("没有安装 pywinpty，读不了 Grok Build 的界面")
        return None
    program = exe or default_cli()
    if not program.exists():
        LOG.info("本机没有 Grok Build（%s）", program)
        return None
    folder = workdir or cli_workdir()
    folder.mkdir(parents=True, exist_ok=True)
    try:
        process = PtyProcess.spawn(str(program), cwd=str(folder), dimensions=(45, 160),
                                   env={**os.environ, "TERM": "xterm-256color"})
    except Exception:
        LOG.exception("启动 Grok Build 失败")
        return None
    raw: list[str] = []
    stop = threading.Event()

    def reader() -> None:  # 终端输出随时会来，另开一个线程不停地收
        while not stop.is_set():
            try:
                raw.append(process.read(65536))
            except EOFError:
                return
            except Exception:
                time.sleep(0.2)

    threading.Thread(target=reader, daemon=True).start()
    try:
        time.sleep(3)
        try:  # 第一次在这个目录里启动时，Grok Build 会问「信任这个目录吗」：回车选中「Yes, proceed」。
            # 这个目录是看板自己的空目录；信任的回答记在 Grok Build 的配置里，以后不再问。
            process.write("\r")
        except Exception:
            LOG.debug("回答 Grok Build 的信任提问时出错", exc_info=True)
        time.sleep(wait_seconds)
        try:  # 打开 /usage 窗口：里面有下次重置的时间和已用百分比
            process.write("/usage")
            time.sleep(0.6)
            process.write("\r")
        except Exception:
            LOG.debug("打开 Grok Build 的用量窗口时出错", exc_info=True)
        time.sleep(USAGE_WAIT_SECONDS)
        return parse_weekly("".join(raw))
    finally:
        stop.set()
        try:  # 让 Grok Build 自己退出；退不掉再结束它的进程
            process.write("\r/exit\r")
            time.sleep(1.5)
        except Exception:
            LOG.debug("通知 Grok Build 退出时出错", exc_info=True)
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, check=False)


def cli_workdir() -> Path:
    from . import paths

    return paths.user_data_dir() / "grok-cli"
