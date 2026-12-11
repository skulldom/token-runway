"""读到的模型名单。和界面、浏览器无关，测试里用假的数据代替。"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ModelListResult:
    wallet_id: str
    status: str  # ok / no_session 还没登录 / not_found 这次没读到 / error 页面打不开等
    message: str = ""
    models: list[str] = field(default_factory=list)
    source: str = ""  # 接口 / 页面文字 / 指定字段
