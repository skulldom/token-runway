"""看板状态：某一时刻给界面看的一份数据。全部是能直接转成 JSON 的普通类型。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class WindowCard:
    """用量台里的一个时间窗口（5 小时、周、月）。"""

    label: str
    used: float | None = None
    total: float | None = None
    ratio: float | None = None  # 剩余比例 0~1
    reset_at: str | None = None  # 本地时间，带时区
    level: str = "none"  # none / ok / warn / danger


@dataclass
class ModelCard:
    """一张卡上的模型名单信息。"""

    state: str = ""             # ok 读到了 / failed 这次没读到 / not_provided 用量台没给 / no_session 还没登录 / "" 还没查过
    message: str = ""           # 最近一次查询的说明
    names: list[str] = field(default_factory=list)      # 上次读到的名单
    added: list[str] = field(default_factory=list)      # 和上一份相比新增的
    removed: list[str] = field(default_factory=list)    # 和上一份相比下架的
    checked_at: str | None = None  # 名单是什么时候读到的
    source: str | None = None      # 从哪里读到的
    baseline: bool = False         # 这份名单是不是第一次记录下来的


@dataclass
class ProviderCard:
    key: str
    name: str
    ok: bool = True
    error: str | None = None
    windows: list[WindowCard] = field(default_factory=list)
    level: str = "none"
    models: ModelCard | None = None


@dataclass
class WalletCard:
    id: str
    title: str
    status: str  # ok / need_credentials / waiting_login / session_expired / need_verification / login_failed / not_found / error
    message: str = ""
    weekly: bool = False
    remaining: float | None = None
    used: float | None = None
    total: float | None = None
    unit: str | None = None
    expires_at: str | None = None
    reset_at: str | None = None
    days: float | None = None          # 还能用几天；周额度是几天后重置
    basis: str | None = None           # consumption 按消耗 / expiry 按到期 / reset 按重置
    daily_drop: float | None = None    # 日均消耗
    note: str = ""                     # 算不出天数时的说明
    exhaust_before_reset: bool | None = None  # 周额度：重置前会不会用完
    level: str = "none"  # none / ok / warn / danger
    source: str | None = None          # 数字从哪里读到的
    updated_at: str | None = None      # 最后一次读到的时间
    stale: bool = False                # 这次没读到，显示的是上次的数字
    has_credentials: bool = False
    has_session: bool = False
    models: ModelCard | None = None
    points_per_usd: float = 0.0  # 多少积分等于 1 美元；0 表示不换算


@dataclass
class BoardState:
    refreshing: bool = False
    last_refresh_at: str | None = None
    next_refresh_at: str | None = None
    refresh_minutes: int = 15
    desk_configured: bool = False
    desk_error: str | None = None
    hide_wallets: bool = False  # 「网页账号」这一块是否收起来
    providers: list[ProviderCard] = field(default_factory=list)
    wallets: list[WalletCard] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)
