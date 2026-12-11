"""把读到的结果整理成一张卡的数据。纯函数，不碰浏览器和文件。"""

from __future__ import annotations

from datetime import datetime

from .config import WalletConfig
from .model_store import ModelRecord
from .model_watch import desk_key
from .models import ModelCard, ProviderCard, WalletCard, WindowCard
from .runway import estimate_balance, estimate_weekly
from .snapshots import Snapshot
from .usage_desk import UsageProvider
from .web_extract import Reading
from .web_result import WebResult

STATUS_TEXT = {
    "pending": "等待读取",
    "need_credentials": "还没有登录这个网站",
    "waiting_login": "正在登录",
    "session_expired": "登录已失效，需要重新登录",
    "need_verification": "登录需要验证码或二次验证",
    "login_failed": "登录没有成功",
    "not_found": "页面上没找到剩余额度",
    "error": "读取时出错",
}
URGENT_DAYS = 1.0   # 还能用不到 1 天：告急
TIGHT_DAYS = 3.0    # 不到 3 天：偏紧
LOW_RATIO = 0.10    # 剩余不到 10%
TIGHT_RATIO = 0.25


def _iso(value: datetime | None) -> str | None:
    return value.isoformat(timespec="seconds") if value is not None else None


def _level_days(days: float | None) -> str:
    if days is None:
        return "none"
    return "danger" if days <= URGENT_DAYS else "warn" if days <= TIGHT_DAYS else "ok"


def _level_ratio(ratio: float | None) -> str:
    if ratio is None:
        return "none"
    return "danger" if ratio <= LOW_RATIO else "warn" if ratio <= TIGHT_RATIO else "ok"


def _with_reading(
    card: WalletCard, reading: Reading, history: list[Snapshot], now: datetime, read_at: datetime, stale: bool = False
) -> WalletCard:
    card.remaining, card.used, card.total, card.unit = reading.remaining, reading.used, reading.total, reading.unit
    card.expires_at, card.reset_at = _iso(reading.expires_at), _iso(reading.reset_at)
    card.source, card.updated_at, card.stale = reading.path, _iso(read_at), stale
    ratio = reading.remaining / reading.total if reading.total and reading.remaining is not None else None
    if card.weekly:
        runway = estimate_weekly(history, now, reading.used, reading.total, reading.reset_at)
        card.note, card.exhaust_before_reset = runway.note, runway.exhaust_before_reset
        if reading.reset_at is None and reading.path == "Grok Build":
            card.note = "来自本机 Grok Build。下次重置的时间要登录网页后才看得到"
        if runway.exhaust_before_reset or (ratio is not None and ratio <= LOW_RATIO):
            card.level = "danger"
        else:
            card.level = "ok" if runway.exhaust_before_reset is False else "none"
    else:
        runway = estimate_balance(history, now, reading.expires_at)
        card.note = runway.note
        card.level = _level_days(runway.days)
        if ratio is not None and ratio <= LOW_RATIO and card.level != "danger":
            card.level = "warn"  # 天数看着还够，但剩得很少
    card.days, card.basis, card.daily_drop = runway.days, runway.basis, runway.daily_drop
    return card


def card_from_result(
    wallet: WalletConfig,
    result: WebResult,
    history: list[Snapshot],
    now: datetime,
    last: tuple[Reading, datetime] | None,
    has_credentials: bool,
    has_session: bool,
    models: "ModelCard | None" = None,
) -> WalletCard:
    """一次读取的结果变成卡。这次没读到但以前读到过，就显示上次的数字并标出来。"""
    card = WalletCard(
        id=wallet.id, title=wallet.title, status=result.status, weekly=wallet.weekly,
        message=result.message or STATUS_TEXT.get(result.status, ""),
        has_credentials=has_credentials, has_session=has_session, models=models,
        points_per_usd=wallet.points_per_usd,
    )
    if result.status == "ok" and result.reading is not None:
        return _with_reading(card, result.reading, history, now, now)
    if not result.message and card.status in STATUS_TEXT:
        card.message = STATUS_TEXT[card.status]
    if last is not None:
        return _with_reading(card, last[0], history, now, last[1], stale=True)
    return card


def model_card(record: "ModelRecord") -> "ModelCard | None":
    """模型名单的记录变成卡片上显示的信息。还没查过时返回 None，卡片上不显示这一块。"""
    if not record.state:
        return None
    return ModelCard(
        state=record.state, message=record.message, names=list(record.names), added=list(record.added),
        removed=list(record.removed), checked_at=record.checked_at, source=record.source,
        baseline=record.baseline,
    )


def provider_cards(
    providers: list[UsageProvider], models: dict[str, ModelCard | None] | None = None
) -> list[ProviderCard]:
    cards: list[ProviderCard] = []
    for provider in providers:
        windows = [
            WindowCard(label=w.label, used=w.used, total=w.total, ratio=w.remaining_ratio,
                       reset_at=_iso(w.reset_at), level=_level_ratio(w.remaining_ratio))
            for w in provider.windows
        ]
        ratios = [w.ratio for w in windows if w.ratio is not None]
        level = "danger" if not provider.ok else _level_ratio(min(ratios)) if ratios else "none"
        cards.append(ProviderCard(key=provider.key, name=provider.name, ok=provider.ok, error=provider.error,
                                  windows=windows, level=level, models=(models or {}).get(desk_key(provider.key))))
    return cards
