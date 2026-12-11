"""读网页钱包的结果。"""

from __future__ import annotations

from dataclasses import dataclass

from .web_extract import Reading

# status 的取值：
# ok               读到了
# pending          还没开始读（刚打开看板时）
# need_credentials 还没填账号
# waiting_login    正在弹出的浏览器里登录
# session_expired  登录态失效，也没有账密可用来重登
# need_verification 登录需要验证码或二次验证
# login_failed     登录没成功
# not_found        登录了，但页面上没找到余额
# error            页面打不开等其它错误


@dataclass
class WebResult:
    wallet_id: str
    status: str
    message: str = ""
    reading: Reading | None = None
