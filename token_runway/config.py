"""配置读取。本机配置在用户目录的 config.json，仓库里只放示例。

用量台地址属于敏感信息，界面上填的会进加密文件；这里读到的是空值。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import paths
from .app_logging import get_logger

LOG = get_logger("config")

DEFAULT_WALLETS: list[dict[str, Any]] = [
    {"id": "b-ai", "title": "b.ai", "kind": "web", "login_url": "https://chat.b.ai/"},
    {"id": "sssaicode", "title": "sssaicode", "kind": "web", "login_url": "https://www.sssaicode.com/"},
    {"id": "claudeagent", "title": "claudeagent", "kind": "web", "login_url": "https://claudeagent.com.cn/"},
    {"id": "ant-token-plan", "title": "蚂蚁 Token Plan", "kind": "web",
     "login_url": "https://maas.antdigital.com/console/token-plan-agent"},
    {"id": "teleai", "title": "天翼云", "kind": "web",
     "login_url": "https://console.teleai.com.cn/model-service-web/system-management/activation-management"},
    {"id": "grok", "title": "Grok", "kind": "web", "login_url": "https://grok.com/dashboard", "window": "weekly"},
]


# 看板里的网站和 CC Switch 里接口域名的对应关系（域名里包含这段字的配置就是这一家）
DEFAULT_API_HOSTS = {
    "b-ai": "api.b.ai",
    "sssaicode": "sssaicode",
    "claudeagent": "claudeagent",
    "ant-token-plan": "antdigital",
    "teleai": "teleai",
}


@dataclass
class WalletConfig:
    id: str
    title: str
    login_url: str
    window: str = "balance"  # balance：看余额下降；weekly：只看本周这一池
    login: dict[str, str] = field(default_factory=dict)       # 登录框选择器覆盖
    xhr_url_patterns: list[str] = field(default_factory=list)  # 余额接口地址关键词
    json_paths: dict[str, str] = field(default_factory=dict)   # 余额字段的精确路径
    dom_selectors: dict[str, str] = field(default_factory=dict)  # 页面元素选择器
    # 二期：模型名单在哪里读。都留空时按默认顺序自动找（接口 → 页面文字）
    models_url: str = ""            # 模型页面的地址；留空用 login_url
    models_json_path: str = ""      # 接口返回里模型名单的字段路径，比如 data
    models_selector: str = ""       # 页面上放模型名单的元素选择器
    # 有的人机验证（Cloudflare 一类）会一直拦住后台浏览器，只有带窗口的浏览器能通过。
    # 打开这个开关后，这个网站改用带窗口的浏览器读取，窗口放在屏幕外面，不会弹到眼前。
    needs_window: bool = False
    # 保存下来的验证结果和当时的浏览器绑定，下次带着它反而通不过。打开后每次读取都不带旧的验证 Cookie。
    drop_verification_cookies: bool = False
    # 模型名单也可以用接口密钥向网站查询（比从页面上读可靠）。api_host 是这家接口地址的域名的一部分，
    # 程序据此到本机 CC Switch 的配置里找到对应的密钥。留空表示不用这种方式。
    api_host: str = ""
    points_per_usd: float = 0.0  # 多少积分等于 1 美元（比如 b.ai 是 1000000）；0 表示不换算

    @property
    def weekly(self) -> bool:
        return self.window == "weekly"


@dataclass
class AppConfig:
    refresh_minutes: int = 15
    usage_desk_base_url: str = ""
    verification_wait_minutes: int = 30
    browser_proxy: str = ""  # 浏览器访问网页账号要走的代理，比如 http://127.0.0.1:7897；不用代理就留空
    desk_hidden: list[str] = field(default_factory=list)  # 用量台里不显示的那几家，比如 ["ant"]
    hide_wallets: bool = False  # 不看中转站时，把「网页账号」这一块收起来
    use_ccswitch: bool = True   # 模型名单：用本机 CC Switch 里各家的接口密钥向网站查询
    ccswitch_db: str = ""       # CC Switch 数据库的位置；留空用默认位置
    use_grok_login: bool = True  # Grok 的模型名单：用本机 Grok 命令行工具留下的登录信息查询
    wallets: list[WalletConfig] = field(default_factory=list)

    def wallet(self, wallet_id: str) -> WalletConfig | None:
        for item in self.wallets:
            if item.id == wallet_id:
                return item
        return None


def _as_str_dict(value: object) -> dict[str, str]:
    if not isinstance(value, dict):
        return {}
    return {str(k): str(v) for k, v in value.items() if isinstance(v, (str, int, float))}


def _wallet_from(raw: dict[str, Any]) -> WalletConfig:
    patterns = raw.get("xhr_url_patterns")
    return WalletConfig(
        id=str(raw["id"]),
        title=str(raw.get("title") or raw["id"]),
        login_url=str(raw.get("login_url") or ""),
        window=str(raw.get("window") or "balance"),
        login=_as_str_dict(raw.get("login")),
        xhr_url_patterns=[str(p) for p in patterns] if isinstance(patterns, list) else [],
        json_paths=_as_str_dict(raw.get("json_paths")),
        dom_selectors=_as_str_dict(raw.get("dom_selectors")),
        models_url=str(raw.get("models_url") or ""),
        models_json_path=str(raw.get("models_json_path") or ""),
        models_selector=str(raw.get("models_selector") or ""),
        needs_window=bool(raw.get("needs_window", False)),
        drop_verification_cookies=bool(raw.get("drop_verification_cookies", False)),
        api_host=str(raw.get("api_host") or DEFAULT_API_HOSTS.get(str(raw["id"]), "")),
        points_per_usd=float(raw.get("points_per_usd") or 0),
    )


def parse_config(raw: dict[str, Any]) -> AppConfig:
    wallets_raw = raw.get("wallets")
    if not isinstance(wallets_raw, list) or not wallets_raw:
        wallets_raw = DEFAULT_WALLETS
    wallets = [_wallet_from(item) for item in wallets_raw if isinstance(item, dict) and item.get("id")]
    return AppConfig(
        refresh_minutes=max(1, int(raw.get("refresh_minutes") or 15)),
        usage_desk_base_url=str(raw.get("usage_desk_base_url") or "").strip(),
        verification_wait_minutes=max(1, int(raw.get("verification_wait_minutes") or 30)),
        browser_proxy=str(raw.get("browser_proxy") or "").strip(),
        desk_hidden=[str(name) for name in raw.get("desk_hidden", [])] if isinstance(raw.get("desk_hidden"), list) else [],
        hide_wallets=bool(raw.get("hide_wallets", False)),
        use_ccswitch=bool(raw.get("use_ccswitch", True)),
        ccswitch_db=str(raw.get("ccswitch_db") or ""),
        use_grok_login=bool(raw.get("use_grok_login", True)),
        wallets=wallets,
    )


def _example_path() -> Path:
    return Path(__file__).resolve().parent.parent / "config.example.json"


def save_setting(key: str, value: object, path: Path | None = None) -> None:
    """改本机配置里的一项，其它设置原样保留。"""
    target = path or paths.config_file()
    try:
        raw = json.loads(target.read_text(encoding="utf-8")) if target.exists() else {}
    except (OSError, ValueError):
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    raw[key] = value
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + ".tmp")
    temp.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, target)


def load_config(path: Path | None = None) -> AppConfig:
    """读本机配置；第一次没有就从仓库里的示例拷一份过去。"""
    target = path or paths.config_file()
    if not target.exists():
        example = _example_path()
        if example.exists():
            target.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
            LOG.info("本机配置不存在，已按示例生成 %s", target)
            return parse_config(json.loads(example.read_text(encoding="utf-8")))
        return parse_config({})
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        LOG.error("配置 %s 读不了（%s），改用默认配置", target, exc)
        return parse_config({})
    if not isinstance(raw, dict):
        LOG.error("配置 %s 不是对象，改用默认配置", target)
        return parse_config({})
    return parse_config(raw)
