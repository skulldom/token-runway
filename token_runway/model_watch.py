"""模型名单的查询安排：默认每天一次，和余额的 15 分钟刷新互不相干。

打开窗口时，距上次查询不到一天就直接用上次的名单，不再请求。
有新增或下架时通知一次；同一次变化不再通知第二次。
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable

from .app_logging import get_logger
from .api_models import ApiResult, fetch_models
from .ccswitch import find_source
from pathlib import Path

from .config import DEFAULT_API_HOSTS, AppConfig, WalletConfig
from .model_result import ModelListResult
from .grok_local import XAI_API, local_token
from .model_store import FAILED, NOT_FOUND, NO_SESSION, NOT_PROVIDED, OK, ModelStore
from .timeutil import now_local
from .usage_desk import KNOWN_PROVIDERS, UsageProvider

LOG = get_logger("model_watch")
INTERVAL = timedelta(days=1)   # 查询间隔
RETRY = timedelta(minutes=30)  # 没读到时，隔多久再试
LISTED = 5  # 通知里最多列出几个模型名
DESK_UNREACHABLE = "这次没读到用量台"  # 用量台整体读不到时写在四张卡上的说明


def web_key(wallet_id: str) -> str:
    return f"web:{wallet_id}"


def desk_key(provider_key: str) -> str:
    return f"desk:{provider_key}"


@dataclass
class ModelChange:
    key: str
    title: str
    added: list[str]
    removed: list[str]

    def summary(self) -> str:
        return "；".join(part for part in (
            f"新增 {len(self.added)} 个模型：{_names(self.added)}" if self.added else "",
            f"下架 {len(self.removed)} 个模型：{_names(self.removed)}" if self.removed else "",
        ) if part)


def _names(names: list[str]) -> str:
    shown = "、".join(names[:LISTED])
    return shown if len(names) <= LISTED else f"{shown} 等 {len(names)} 个"


class ModelWatcher:
    def __init__(
        self, config: AppConfig, models: ModelStore, reader_factory: Callable[[], object],
        desk_reader: Callable[[], list[UsageProvider]], notify: Callable[[str, str], bool],
        on_change: Callable[[], None],
    ) -> None:
        self.config = config
        self.models = models
        self._new_reader = reader_factory
        self._desk_reader = desk_reader
        self._notify = notify
        self._on_change = on_change
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._forced: set[str] = set()  # 刚登录成功的网站，下一次查询一定要带上
        self._forced_lock = threading.Lock()
        ccswitch_db = config.ccswitch_db.strip()
        self._ccswitch_db = Path(ccswitch_db) if ccswitch_db else None
        self._forced.update(k for k in models.keys() if models.get(k).state == NOT_FOUND)
        self._thread: threading.Thread | None = None

    # ---------- 什么时候查 ----------

    def _due(self, key: str, now: datetime) -> bool:
        record = self.models.get(key)
        if record.attempted_at is None:
            return True
        if key in self._forced:  # 刚登录成功的网站：不等重试时间，马上再查一次
            return True
        return now - datetime.fromisoformat(record.attempted_at) >= self._wait_for(record)

    @staticmethod
    def _wait_for(record) -> timedelta:
        """这次查询之后隔多久再查。

        读到了名单、确认用量台不给名单、或者页面上找不到名单：都算查过了，隔一天。
        没登录或页面打不开才隔半小时重试，免得为一个找不到名单的网站反复打开浏览器。
        """
        return INTERVAL if record.state in (OK, NOT_PROVIDED, NOT_FOUND) else RETRY

    def _seconds_until_due(self) -> float:
        now = now_local()
        moments = []
        for key in self.models.keys():
            record = self.models.get(key)
            if record.attempted_at is not None:
                moments.append(datetime.fromisoformat(record.attempted_at) + self._wait_for(record))
        if not moments or any(moment <= now for moment in moments):
            return 60.0
        return min((moment - now).total_seconds() for moment in moments)

    # ---------- 查一轮 ----------

    def refresh_once(self) -> list[ModelChange]:
        """查到期的那些，返回这次发现的变化。通知发出去后记下，下次不再发。"""
        now = now_local()
        changes: list[ModelChange] = []
        due_wallets = [w for w in self.config.wallets if self._due(web_key(w.id), now)]
        for wallet in list(due_wallets):  # 先用接口密钥查，能查到的就不用再打开网页
            result = self._query_api(wallet)
            if result is not None:
                due_wallets.remove(wallet)
                changes += [change for change in [self._record(wallet, result, now, "接口")] if change is not None]
        if due_wallets:
            reader = self._new_reader()
            try:
                changes += [c for w in due_wallets if (c := self._check_wallet(reader, w, now)) is not None]
            finally:
                reader.close()
        with self._forced_lock:
            self._forced -= {web_key(w.id) for w in due_wallets}  # 只清掉这一轮已经查过的
        desk_keys = [desk_key(key) for key, _name, _words in KNOWN_PROVIDERS]
        if any(self._due(key, now) for key in desk_keys):
            changes += self._check_desk(now)
        with self._forced_lock:
            self._forced -= set(desk_keys)  # 只清掉这一轮已经查过的
        announced = set()
        for change in changes:
            self._announce(change)
            announced.add(change.key)
        for key in self.models.pending():  # 以前没发出去的通知，现在补发；这一轮刚试过的不重复试
            if key not in announced:
                record = self.models.get(key)
                self._announce(ModelChange(key, self._title_of(key), record.added, record.removed))
        return changes

    def _title_of(self, key: str) -> str:
        """记录对应的网站名：web:b-ai → b.ai，desk:minimax → MiniMax Coding Plan。"""
        kind, _, name = key.partition(":")
        if kind == "web":
            wallet = self.config.wallet(name)
            if wallet is not None:
                return wallet.title
        else:
            title = next((title for provider, title, _words in KNOWN_PROVIDERS if provider == name), None)
            if title is not None:
                return title
        return name

    def _query_api(self, wallet: WalletConfig) -> ApiResult | None:
        """用接口密钥向网站查询模型名单。这一家没有可用密钥时返回 None，交给网页登录状态去读。"""
        if wallet.id == "grok" and self.config.use_grok_login:
            token, note = local_token()
            if token is not None:
                return fetch_models(XAI_API, token)
            if note and not wallet.api_host:  # 本机 Grok 登录过但已过期：在卡片上写明，不去打开网页
                return ApiResult("error", note)
        if not self.config.use_ccswitch:
            return None
        host = wallet.api_host or DEFAULT_API_HOSTS.get(wallet.id, "")
        source = find_source(host, self._ccswitch_db) if host else None
        if source is None:
            return None
        return fetch_models(source.base_url, source.api_key)

    def _record(self, wallet: WalletConfig, result: ApiResult, now: datetime, source: str) -> ModelChange | None:
        """把接口查到的结果记下来。"""
        key = web_key(wallet.id)
        cleared = self.models.cleared_count(key)
        if result.status == "ok":
            record = self.models.succeed(key, result.models, source, now, cleared)
            self._on_change()
            return ModelChange(key, wallet.title, record.added, record.removed) if record.changed else None
        self.models.fail(key, NOT_FOUND if result.status == "not_found" else FAILED, result.message, now, cleared)
        self._on_change()
        return None

    def _check_wallet(self, reader: object, wallet: WalletConfig, now: datetime) -> ModelChange | None:
        """用保存的网页登录状态读模型名单。"""
        key = web_key(wallet.id)
        cleared = self.models.cleared_count(key)
        try:
            result: ModelListResult = reader.read_models(wallet)
        except Exception:
            LOG.exception("%s：读取模型名单时出错", wallet.id)
            result = ModelListResult(wallet.id, "error", "读取时出错，详情见日志")
        if result.status == "ok":
            record = self.models.succeed(key, result.models, result.source, now, cleared)
            self._on_change()
            return ModelChange(key, wallet.title, record.added, record.removed) if record.changed else None
        state = {"no_session": NO_SESSION, "not_found": NOT_FOUND}.get(result.status, FAILED)
        self.models.fail(key, state, result.message, now, cleared)
        self._on_change()
        return None

    def _check_desk(self, now: datetime) -> list[ModelChange]:
        """用量台四家：快照里带了模型名就用，没带就写明，不另外登录。"""
        due = [desk_key(key) for key, _name, _words in KNOWN_PROVIDERS if self._due(desk_key(key), now)]
        try:
            providers = {p.key: p for p in self._desk_reader()}
        except Exception as exc:
            LOG.warning("查模型名单时读不到用量台（%s）", exc.__class__.__name__)
            for key in due:
                self.models.fail(key, FAILED, DESK_UNREACHABLE, now)
            self._on_change()
            return []
        changes: list[ModelChange] = []
        for provider_key, title, _words in KNOWN_PROVIDERS:
            key = desk_key(provider_key)
            if key not in due:  # 只处理这一轮到期的，别把没到期的几家的查询时间也刷新掉
                continue
            provider = providers.get(provider_key)
            if provider is None:
                self.models.fail(key, FAILED, "用量台没有返回这一家", now)
            elif not provider.ok:
                self.models.fail(key, FAILED, f"用量台这一家没读到：{provider.error or ''}".rstrip("："), now)
            elif provider.models:
                record = self.models.succeed(key, provider.models, "用量台快照", now)
                if record.changed:
                    changes.append(ModelChange(key, title, record.added, record.removed))
            else:
                self.models.fail(key, NOT_PROVIDED, "用量台没给模型", now)
        self._on_change()
        return changes

    def _announce(self, change: ModelChange) -> None:
        if self._notify(change.title, change.summary()):
            self.models.mark_notified(change.key)
        else:
            LOG.warning("%s 的模型变化这次没能通知，下次打开看板时再试", change.title)

    # ---------- 后台线程 ----------

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="model-watch", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def check_desk_soon(self) -> None:
        """用量台现在读得到了（比如刚填好地址）：让那四张卡的模型信息马上补查，不等重试时间。"""
        with self._forced_lock:
            self._forced.update(desk_key(key) for key, _name, _words in KNOWN_PROVIDERS)
        self._wake.set()

    def wake(self, wallet_id: str | None = None) -> None:
        """叫醒查询线程。

        带上钱包 id 表示这个网站刚读到余额、已经登录：它的模型名单如果上次因为没登录而没读到，
        下一轮不等重试时间，马上再查。其它情况按正常间隔。
        """
        if wallet_id is not None:
            record = self.models.get(web_key(wallet_id))
            if record.state == NO_SESSION:
                with self._forced_lock:
                    self._forced.add(web_key(wallet_id))
        self._wake.set()

    def _run(self) -> None:
        while True:
            try:
                self.refresh_once()
            except Exception:
                LOG.exception("这一轮模型名单查询出错，下一轮继续")
            self._wake.wait(timeout=self._seconds_until_due())
            self._wake.clear()
            if self._stop.is_set():
                return
