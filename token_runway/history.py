"""打开看板时，先用存下来的快照把上次读到的数字显示出来。"""

from __future__ import annotations

from datetime import datetime, timedelta

from .config import WalletConfig
from .secrets_store import SecretsStore
from .snapshots import Snapshot, SnapshotStore
from .web_extract import Reading

WINDOW = timedelta(days=7)


def reading_of(snapshot: Snapshot) -> Reading:
    """把一条快照还原成一次读数。"""
    return Reading(
        remaining=snapshot.remaining, used=snapshot.used, total=snapshot.total, unit=snapshot.unit,
        expires_at=snapshot.expires_at, reset_at=snapshot.reset_at, path=snapshot.source or "",
    )


def last_readings(
    snapshots: SnapshotStore, store: SecretsStore, wallets: list[WalletConfig], now: datetime
) -> dict[str, tuple[Reading, datetime]]:
    """每个已配置钱包最近 7 天内的最后一条快照。"""
    found: dict[str, tuple[Reading, datetime]] = {}
    for wallet in wallets:
        if not (store.credentials(wallet.id) or store.session(wallet.id)):
            continue
        snapshot = snapshots.latest(wallet.id)
        if snapshot is not None and snapshot.remaining is not None and now - snapshot.captured_at <= WINDOW:
            found[wallet.id] = (reading_of(snapshot), snapshot.captured_at)
    return found
