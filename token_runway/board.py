"""看板服务：定时读用量台和各网页钱包，整理成一份状态交给窗口。

读取在后台线程里做，每 refresh_minutes 一轮，也可以手动触发。
一家读不到只记在它自己的卡上，其它卡照常显示。
"""

from __future__ import annotations

import threading
from pathlib import Path
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Callable

from .app_logging import get_logger
from .cards import card_from_result, model_card, provider_cards
from .config import AppConfig, WalletConfig, save_setting
from .history import last_readings
from .login_manager import LoginManager
from .model_watch import DESK_UNREACHABLE, desk_key, web_key
from .models import BoardState, ModelCard, WalletCard
from .model_store import ModelStore
from .reader import BatchReader, Reader
from .secrets_store import SecretsStore
from .snapshots import Snapshot, SnapshotStore
from .timeutil import now_local
from .usage_desk import UsageDeskError, UsageProvider, fetch_snapshots
from .web_extract import Reading
from .web_result import WebResult

LOG = get_logger("service")
WINDOW = timedelta(days=7)      # 估天数看最近 7 天
KEEP_DAYS = timedelta(days=8)   # 快照保留 8 天
UNCONFIGURED = "还没有填写这个网站的账号"


def _iso(value: datetime | None) -> str | None:
    return value.isoformat(timespec="seconds") if value is not None else None


class BoardService:
    """看板的全部状态和操作。窗口只调用这里的方法。"""

    def __init__(self, config: AppConfig, store: SecretsStore, snapshots: SnapshotStore,
                 reader_factory: Callable[[], Reader] | None = None,
                 model_store: ModelStore | None = None, config_path: Path | None = None) -> None:
        self.config = config
        self._config_path = config_path  # 设置写回哪个配置文件；不传就是本机那个
        self.store = store
        self.snapshots = snapshots
        self.logins = LoginManager(config, store, self._login_progress, self._login_result)
        self.on_change: Callable[[], None] | None = None
        self._new_reader = reader_factory or (lambda: BatchReader(store, config.browser_proxy, config.use_grok_login))
        self._lock = threading.RLock()
        self._state = BoardState(refresh_minutes=config.refresh_minutes, hide_wallets=config.hide_wallets)
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._paused: set[str] = set()  # 登录没成功的钱包，等人点「登录」再试
        self._prompted: set[str] = set()  # 已经为它自动弹过验证窗口的钱包，不再反复弹
        self._last: dict[str, tuple[Reading, datetime]] = {}
        self._thread: threading.Thread | None = None
        self.models = model_store  # 二期的模型名单存储。不传就不显示模型信息
        self.on_desk_changed: Callable[[], None] | None = None  # 用量台恢复读取后通知
        self.on_login: Callable[[str], None] | None = None  # 某个钱包登录成功后通知（二期用它去查模型名单）
        self._desk_providers: list[UsageProvider] | None = None
        self._take_desk_url_from_config()
        self._restore_wallets()

    def _model_cards(self) -> dict[str, ModelCard]:
        if self.models is None:
            return {}
        with self._lock:
            keys = [web_key(card.id) for card in self._state.wallets] + [desk_key(p.key) for p in self._desk_providers or []]
        return {key: model_card(self.models.get(key)) for key in keys}

    def reload_models(self) -> None:
        """模型名单有了变化：把每张卡上的名单信息换成最新的。"""
        if self.models is None:
            return
        with self._lock:
            cards = {web_key(card.id): model_card(self.models.get(web_key(card.id))) for card in self._state.wallets}
            self._state.wallets = [replace(card, models=cards.get(web_key(card.id))) for card in self._state.wallets]
            self._state.providers = provider_cards(self._desk_providers or [], self._model_cards())
        self._notify()

    def _take_desk_url_from_config(self) -> None:
        """配置文件里手填的用量台地址，挪进加密文件保存。"""
        url = self.config.usage_desk_base_url
        if url and not self.store.usage_desk_url():
            self.store.set_usage_desk_url(url)
        self._state.desk_configured = bool(self.store.usage_desk_url())

    def _restore_wallets(self) -> None:
        """刚打开时：登录过的钱包先显示上次读到的数字，其它显示未配置。"""
        self._last = last_readings(self.snapshots, self.store, self.config.wallets, now_local())
        cards = []
        for wallet in self.config.wallets:
            configured = bool(self.store.credentials(wallet.id) or self.store.session(wallet.id))
            status = "pending" if configured else "need_credentials"
            cards.append(self._card(wallet, WebResult(wallet.id, status)))
        self._state.wallets = cards

    # ---------- 窗口调用的操作 ----------

    def state(self) -> dict:
        with self._lock:
            return self._state.to_dict()

    def refresh_now(self) -> None:
        """要求再读一轮。正在读的那一轮结束后马上开始。"""
        self._wake.set()

    def set_desk_url(self, url: str) -> None:
        url = url.strip()
        if not url.lower().startswith(("http://", "https://")):
            raise ValueError("用量台地址要以 http:// 或 https:// 开头")
        self.store.set_usage_desk_url(url)
        self._set(desk_configured=True)
        self.refresh_now()

    def set_hide_wallets(self, hidden: bool) -> None:
        """收起或展开「网页账号」这一块，并记到本机配置里，下次打开保持不变。"""
        self.config.hide_wallets = hidden
        save_setting("hide_wallets", hidden, self._config_path)
        self._set(hide_wallets=hidden)

    def save_and_login(self, wallet_id: str, username: str, password: str) -> None:
        self._wallet(wallet_id)
        if not username.strip() or not password:
            raise ValueError("账号和密码都要填")
        self.store.set_credentials(wallet_id, username.strip(), password)
        self.start_login(wallet_id)

    def start_login(self, wallet_id: str) -> None:
        """弹出浏览器登录这个钱包。有保存的账号密码就自动填表，没有就由人在窗口里登录。"""
        wallet = self._wallet(wallet_id)
        with self._lock:
            self._paused.discard(wallet_id)
            self._prompted.discard(wallet_id)
        reason = self.logins.start(wallet)
        if reason:
            raise RuntimeError(reason)

    def forget(self, wallet_id: str) -> None:
        """清除这个钱包的账号、密码、登录态和消耗记录。"""
        wallet = self._wallet(wallet_id)
        self.logins.cancel(wallet_id)
        self.store.forget(wallet_id)
        self.snapshots.delete(wallet_id)
        if self.models is not None:
            self.models.forget(web_key(wallet_id))
        with self._lock:
            self._last.pop(wallet_id, None)
            self._paused.discard(wallet_id)
            self._prompted.discard(wallet_id)
        self._replace(self._card(wallet, WebResult(wallet_id, "need_credentials", UNCONFIGURED)))

    # ---------- 后台读取 ----------

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="refresh", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def _run(self) -> None:
        while True:
            try:
                self.refresh_once()
            except Exception:
                LOG.exception("这一轮读取出错，下一轮继续")
            self._wake.wait(timeout=self.config.refresh_minutes * 60)
            self._wake.clear()
            if self._stop.is_set():
                return

    def refresh_once(self) -> None:
        """读一轮：先用量台，再逐个网页钱包。"""
        LOG.info("开始一轮读取")
        self._set(refreshing=True)
        try:
            self._refresh_desk()
            self._refresh_wallets()
            self.snapshots.prune(now_local() - KEEP_DAYS)
        finally:
            now = now_local()
            self._set(refreshing=False, last_refresh_at=_iso(now),
                      next_refresh_at=_iso(now + timedelta(minutes=self.config.refresh_minutes)))
            LOG.info("这一轮读取结束")

    def _refresh_desk(self) -> None:
        url = self.store.usage_desk_url()
        if not url:
            self._desk_providers = None
            self._set(desk_configured=False, desk_error="还没有填写用量台地址", providers=[])
            return
        try:
            providers = fetch_snapshots(url)
        except UsageDeskError as exc:
            LOG.warning("用量台读不到：%s", exc)
            self._desk_providers = None  # 卡片已经清掉，不能再按旧数据生成回来
            self._set(desk_configured=True, desk_error=str(exc), providers=[])
            return
        except Exception:
            LOG.exception("读用量台时出错")
            self._desk_providers = None
            self._set(desk_configured=True, desk_error="读取用量台时出错，详情见日志", providers=[])
            return
        providers = [p for p in providers if p.key not in set(self.config.desk_hidden)]  # 配置里关掉的不显示
        self._desk_providers = providers
        cards = self._model_cards()
        self._set(desk_configured=True, desk_error=None, providers=provider_cards(providers, cards))
        if self.on_desk_changed is not None and any(
            card is not None and card.message == DESK_UNREACHABLE
            for key, card in cards.items() if key.startswith("desk:")
        ):
            self.on_desk_changed()  # 用量台刚恢复（或刚填好地址）：让模型查询马上补上那四张卡的模型信息

    def _refresh_wallets(self) -> None:
        with self._lock:
            paused = set(self._paused)
        pending = [
            w for w in self.config.wallets
            if w.id not in paused and not self.logins.busy(w.id)
            and (self.store.credentials(w.id) or self.store.session(w.id))
        ]
        if not pending:
            return
        reader = self._new_reader()
        try:
            for wallet in pending:
                if self._stop.is_set():
                    break
                self._read_one(reader, wallet)
        finally:
            reader.close()

    def _read_one(self, reader: Reader, wallet: WalletConfig) -> None:
        try:
            result = reader.read(wallet)
        except Exception:
            LOG.exception("%s：读取时出错", wallet.id)
            result = WebResult(wallet.id, "error", "读取时出错，详情见日志")
        self._accept(wallet, result)
        if result.status == "need_verification" and wallet.id not in self._prompted:
            self._prompted.add(wallet.id)
            self.logins.start(wallet)  # 需要验证码：弹出浏览器让人完成这一次，只弹这一次
        elif result.status == "login_failed":
            with self._lock:
                self._paused.add(wallet.id)  # 不反复尝试，等人点「登录」

    def _accept(self, wallet: WalletConfig, result: WebResult) -> None:
        """收下一次读取结果：读到了就记一条快照。"""
        now = now_local()
        if result.status == "ok" and result.reading is not None:
            reading = result.reading
            with self._lock:
                self._last[wallet.id] = (reading, now)
            self.snapshots.add(Snapshot(
                wallet_id=wallet.id, captured_at=now, remaining=reading.remaining, used=reading.used,
                total=reading.total, unit=reading.unit, expires_at=reading.expires_at,
                reset_at=reading.reset_at, source=reading.path,
            ))
        self._replace(self._card(wallet, result))
        if result.status == "ok" and self.on_login is not None:
            self.on_login(wallet.id)  # 读到了余额说明已经登录；模型名单还没读到时，模型查询会马上再查一次

    def _login_progress(self, wallet_id: str, message: str) -> None:
        self._replace(self._card(self._wallet(wallet_id), WebResult(wallet_id, "waiting_login", message)))

    def _login_result(self, wallet_id: str, result: WebResult) -> None:
        self._accept(self._wallet(wallet_id), result)
        with self._lock:
            if result.status == "login_failed":
                self._paused.add(wallet_id)
            else:
                self._paused.discard(wallet_id)

    # ---------- 内部小工具 ----------

    def _wallet(self, wallet_id: str) -> WalletConfig:
        wallet = self.config.wallet(wallet_id)
        if wallet is None:
            raise ValueError("没有这个钱包")
        return wallet

    def _card(self, wallet: WalletConfig, result: WebResult) -> WalletCard:
        with self._lock:
            last = self._last.get(wallet.id)
            models = model_card(self.models.get(web_key(wallet.id))) if self.models is not None else None
        return card_from_result(
            wallet, result, self.snapshots.recent(wallet.id, now_local() - WINDOW), now_local(), last,
            self.store.credentials(wallet.id) is not None, self.store.session(wallet.id) is not None, models,
        )

    def _set(self, **changes: object) -> None:
        with self._lock:
            for name, value in changes.items():
                setattr(self._state, name, value)
        self._notify()

    def _replace(self, card: WalletCard) -> None:
        with self._lock:
            self._state.wallets = [card if item.id == card.id else item for item in self._state.wallets]
        self._notify()

    def _notify(self) -> None:
        if self.on_change is not None:
            self.on_change()
