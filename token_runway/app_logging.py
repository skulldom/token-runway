"""日志：同时写到控制台和用户目录下的滚动文件。密码、Cookie 不写日志。"""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

from . import paths

LOG_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"
_configured = False


def setup(level: int = logging.INFO) -> None:
    """初始化 token_runway 这棵日志树，重复调用只生效一次。"""
    global _configured
    if _configured:
        return
    root = logging.getLogger("token_runway")
    root.setLevel(level)
    root.propagate = False
    formatter = logging.Formatter(LOG_FORMAT)
    console = logging.StreamHandler()
    console.setFormatter(formatter)
    root.addHandler(console)
    target = paths.log_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(
        target, maxBytes=2_000_000, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)
    _configured = True


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"token_runway.{name}")
