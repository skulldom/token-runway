"""本机路径。所有用户数据都落在用户目录下，不进仓库。"""

from __future__ import annotations

import os
from pathlib import Path

ENV_HOME = "TOKEN_RUNWAY_HOME"


def user_dir() -> Path:
    """本机数据根目录。环境变量 TOKEN_RUNWAY_HOME 可覆盖，测试用。"""
    override = os.environ.get(ENV_HOME)
    root = Path(override) if override else Path.home() / ".token-runway"
    root.mkdir(parents=True, exist_ok=True)
    return root


def user_data_dir() -> Path:
    path = user_dir() / "user-data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def secrets_file() -> Path:
    return user_data_dir() / "secrets.dpapi"


def snapshots_db() -> Path:
    return user_data_dir() / "snapshots.db"


def config_file() -> Path:
    return user_dir() / "config.json"


def log_file() -> Path:
    return user_dir() / "logs" / "token-runway.log"
