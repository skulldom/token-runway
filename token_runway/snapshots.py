"""余额快照存储：每 15 分钟记一条，按钱包和时间查。

落在用户目录的 SQLite 文件里，只存额度数字，不存账密。
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import paths
from .timeutil import from_utc_iso, to_utc_iso

_SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    wallet_id   TEXT NOT NULL,
    captured_at TEXT NOT NULL,
    remaining   REAL,
    used        REAL,
    total       REAL,
    unit        TEXT,
    expires_at  TEXT,
    reset_at    TEXT,
    source      TEXT
)
"""
_INDEX = "CREATE INDEX IF NOT EXISTS idx_snapshots_wallet_time ON snapshots (wallet_id, captured_at)"


@dataclass
class Snapshot:
    wallet_id: str
    captured_at: datetime
    remaining: float | None = None
    used: float | None = None
    total: float | None = None
    unit: str | None = None
    expires_at: datetime | None = None
    reset_at: datetime | None = None
    source: str | None = None


def _optional_time(text: object) -> datetime | None:
    return from_utc_iso(text) if isinstance(text, str) else None


def _optional_text(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _optional_number(value: object) -> float | None:
    return float(value) if isinstance(value, (int, float)) else None


def _row_to_snapshot(row: tuple[object, ...]) -> Snapshot:
    wallet_id, captured_at, remaining, used, total, unit, expires_at, reset_at, source = row
    return Snapshot(
        wallet_id=str(wallet_id),
        captured_at=from_utc_iso(str(captured_at)),
        remaining=_optional_number(remaining),
        used=_optional_number(used),
        total=_optional_number(total),
        unit=_optional_text(unit),
        expires_at=_optional_time(expires_at),
        reset_at=_optional_time(reset_at),
        source=_optional_text(source),
    )


class SnapshotStore:
    def __init__(self, path: Path | None = None) -> None:
        self._path = path or paths.snapshots_db()
        self._lock = threading.Lock()
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self._path)) as conn, conn:
            conn.execute(_SCHEMA)
            conn.execute(_INDEX)

    def add(self, snapshot: Snapshot) -> None:
        """记一条快照。"""
        row = (
            snapshot.wallet_id, to_utc_iso(snapshot.captured_at), snapshot.remaining, snapshot.used,
            snapshot.total, snapshot.unit,
            to_utc_iso(snapshot.expires_at) if snapshot.expires_at else None,
            to_utc_iso(snapshot.reset_at) if snapshot.reset_at else None,
            snapshot.source,
        )
        with self._lock, closing(sqlite3.connect(self._path)) as conn, conn:
            conn.execute(
                "INSERT INTO snapshots (wallet_id, captured_at, remaining, used, total, unit,"
                " expires_at, reset_at, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", row,
            )

    def recent(self, wallet_id: str, since: datetime) -> list[Snapshot]:
        """这个钱包从 since 起的快照，按时间从早到晚。"""
        with self._lock, closing(sqlite3.connect(self._path)) as conn:
            rows = conn.execute(
                "SELECT wallet_id, captured_at, remaining, used, total, unit, expires_at, reset_at, source"
                " FROM snapshots WHERE wallet_id = ? AND captured_at >= ? ORDER BY captured_at",
                (wallet_id, to_utc_iso(since)),
            ).fetchall()
        return [_row_to_snapshot(row) for row in rows]

    def latest(self, wallet_id: str) -> Snapshot | None:
        """这个钱包最近的一条快照；没有返回 None。"""
        with self._lock, closing(sqlite3.connect(self._path)) as conn:
            row = conn.execute(
                "SELECT wallet_id, captured_at, remaining, used, total, unit, expires_at, reset_at, source"
                " FROM snapshots WHERE wallet_id = ? ORDER BY captured_at DESC LIMIT 1", (wallet_id,),
            ).fetchone()
        return _row_to_snapshot(row) if row else None

    def delete(self, wallet_id: str) -> int:
        """删掉这个钱包的全部快照（清除账号时用），返回删掉的条数。"""
        with self._lock, closing(sqlite3.connect(self._path)) as conn, conn:
            cursor = conn.execute("DELETE FROM snapshots WHERE wallet_id = ?", (wallet_id,))
            return cursor.rowcount

    def prune(self, older_than: datetime) -> int:
        """删掉 older_than 之前的快照，返回删掉的条数。"""
        with self._lock, closing(sqlite3.connect(self._path)) as conn, conn:
            cursor = conn.execute("DELETE FROM snapshots WHERE captured_at < ?", (to_utc_iso(older_than),))
            return cursor.rowcount
