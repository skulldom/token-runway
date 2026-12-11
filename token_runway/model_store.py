"""每家上次看到的模型名单。存在本机用户目录下，不进仓库。

第一次读到只建立基线，不报「全部新增」。之后读到才和上一份比较。
某一次没读到时保留上一份名单，不比较，免得把暂时的失败报成「全部下架」。
"""

from __future__ import annotations

import json
import os
import threading
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path

from . import paths
from .app_logging import get_logger
from .model_extract import model_diff

LOG = get_logger("models")

OK = "ok"                      # 读到了名单
FAILED = "failed"              # 这次没读到
NOT_PROVIDED = "not_provided"  # 用量台的快照里没有模型名单
NO_SESSION = "no_session"      # 还没登录，没法读
NOT_FOUND = "not_found"        # 页面打开了，但没找到名单


@dataclass
class ModelRecord:
    names: list[str] = field(default_factory=list)    # 上次成功读到的名单，没读到时原样保留
    state: str = ""
    message: str = ""                                  # 最近一次查询的说明
    checked_at: str | None = None                      # 上次成功读到名单的时间
    attempted_at: str | None = None                    # 上次查询的时间，不论成败
    source: str | None = None                          # 名单从哪里读到的
    baseline: bool = False                             # 这份名单是不是第一次记录下来的
    added: list[str] = field(default_factory=list)     # 和上一份相比新增的
    removed: list[str] = field(default_factory=list)   # 和上一份相比下架的
    changed_at: str | None = None
    notified: bool = True                              # 最近一次变化是不是已经提示过
    sources: dict[str, list[str]] = field(default_factory=dict)  # 每种读法上次读到的名单

    @property
    def changed(self) -> bool:
        return bool(self.added or self.removed)


def _iso(now: datetime) -> str:
    return now.isoformat(timespec="seconds")


def _copy(record: ModelRecord) -> ModelRecord:
    return replace(record, names=list(record.names), added=list(record.added), removed=list(record.removed),
                   sources={name: list(names) for name, names in record.sources.items()})


class ModelStore:
    def __init__(self, path: Path | None = None) -> None:
        self._path = path or paths.user_data_dir() / "models.json"
        self._lock = threading.RLock()
        self._records: dict[str, ModelRecord] = self._load()
        self._cleared: dict[str, int] = {}  # 每个记录被清除过几次，用来丢弃清除之前就开始的那次读取

    def _load(self) -> dict[str, ModelRecord]:
        if not self._path.exists():
            return {}
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            return {str(key): ModelRecord(**data) for key, data in raw["providers"].items()}
        except (OSError, ValueError, TypeError, KeyError):
            LOG.exception("模型名单文件 %s 读不了，按还没有记录处理", self._path)
            return {}  # 重新建立基线，不会误报成新增或下架

    def _save(self) -> None:
        data = {"version": 1, "providers": {key: asdict(record) for key, record in self._records.items()}}
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temp = self._path.with_name(self._path.name + ".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temp, self._path)

    def get(self, key: str) -> ModelRecord:
        with self._lock:
            return _copy(self._records[key]) if key in self._records else ModelRecord()

    def keys(self) -> list[str]:
        with self._lock:
            return list(self._records)

    def cleared_count(self, key: str) -> int:
        """这个记录被清除过几次。读取前后各看一次，不一样就说明读取期间账号被清除了。"""
        with self._lock:
            return self._cleared.get(key, 0)

    def succeed(
        self, key: str, names: list[str], source: str, now: datetime, cleared_count: int | None = None
    ) -> ModelRecord:
        """记下这次读到的名单。返回新的记录：第一次是基线，之后带新增和下架。

        cleared_count 是开始读取时的清除次数；读取期间记录被清除过的话，这次结果不记。
        """
        with self._lock:
            old = self._records.get(key)
            if cleared_count is not None and cleared_count != self._cleared.get(key, 0):
                return self.get(key)
            record = ModelRecord(names=list(names), state=OK, checked_at=_iso(now), attempted_at=_iso(now), source=source)
            # 和上一次用同一种读法读到的名单比较。接口和页面文字读到的范围可能不一样，
            # 跨读法直接比较会把读法的切换误报成一批新增或下架。
            previous = list(old.sources.get(source) or []) if old is not None else []
            if not previous and old is not None and old.names and not old.sources and old.source == source:
                previous = list(old.names)  # 旧版本的记录没有按读法分开保存
            if previous:
                record.added, record.removed = model_diff(previous, names)
            else:
                record.baseline = True  # 这种读法第一次读到
            if old is not None and old.changed and not old.notified and not record.changed:
                # 这次的名单没有新的变化：上一次没通知出去的变化继续留着，等通知发出去
                record.added, record.removed = list(old.added), list(old.removed)
                record.changed_at = old.changed_at
            record.notified = not record.changed  # 有变化时，等提示发出去后再标记
            record.sources = {name: list(seen) for name, seen in (old.sources if old is not None else {}).items()}
            record.sources[source] = list(names)
            self._records[key] = record
            self._save()
            return _copy(record)

    def fail(self, key: str, state: str, message: str, now: datetime, cleared_count: int | None = None) -> ModelRecord:
        """这次没读到名单。上一份名单原样保留，不做比较。读取期间记录被清除过的话，这次结果不记。"""
        with self._lock:
            if cleared_count is not None and cleared_count != self._cleared.get(key, 0):
                return self.get(key)
            old = self._records.get(key, ModelRecord())
            record = replace(old, state=state, message=message, attempted_at=_iso(now))
            self._records[key] = record
            self._save()
            return _copy(record)

    def mark_notified(self, key: str) -> None:
        """这次变化已经提示过。之后再打开窗口也不再提示。"""
        with self._lock:
            record = self._records.get(key)
            if record is not None and not record.notified:
                self._records[key] = replace(record, notified=True)
                self._save()

    def forget(self, key: str) -> None:
        """清除账号时一并删掉这个网站的名单记录。"""
        with self._lock:
            self._cleared[key] = self._cleared.get(key, 0) + 1
            if self._records.pop(key, None) is not None:
                self._save()

    def pending(self) -> list[str]:
        """有变化、还没提示过的那些。"""
        with self._lock:
            return [key for key, record in self._records.items() if record.changed and not record.notified]
