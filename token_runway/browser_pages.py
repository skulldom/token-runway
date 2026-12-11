"""网页自动化的页面级动作：收集接口返回、判断是不是登录页、自动填账号密码。

这些函数只能在创建 Playwright 的那个线程里调用。
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, Response

from .app_logging import get_logger
from .config import WalletConfig

LOG = get_logger("browser")

# 页面自己请求的哪些地址可能是余额接口（地址里含这些词）
DEFAULT_URL_PATTERNS = (
    "balance", "quota", "usage", "credit", "wallet", "remain", "subscription", "plan",
    "limit", "billing", "account", "profile", "dashboard", "user", "info", "/me", "status",
    "productresource",  # 天翼云的额度接口 /console/productResource/list
)
LOGIN_URL_RE = re.compile(r"(login|signin|sign-in|sign_in|/auth|sso|passport|authorize)")

# 在密码框前面找一个账号框，标上 data-tr-username
MARK_USERNAME_JS = """() => {
  const visible = el => !el.disabled && el.getClientRects().length > 0;
  const pw = Array.from(document.querySelectorAll('input[type=password]')).find(visible);
  if (!pw) return false;
  pw.setAttribute('data-tr-password', '1');
  const hint = el => [el.name, el.id, el.placeholder, el.getAttribute('aria-label'), el.autocomplete].join(' ');
  const word = /user|account|email|mail|phone|mobile|login|账号|账户|邮箱|邮件|手机|用户/i;
  let best = null, bestScore = 0;
  for (const el of document.querySelectorAll('input')) {
    if (el === pw || !visible(el) || !['text', 'email', 'tel'].includes(el.type)) continue;
    let score = word.test(hint(el)) ? 5 : 0;
    if (el.autocomplete === 'username') score += 10;
    if (el.type === 'email' || el.type === 'tel') score += 2;
    if (score > bestScore) { best = el; bestScore = score; }
  }
  if (!best) return false;
  best.setAttribute('data-tr-username', '1');
  return true;
}"""

# 找一个写着「登录」的按钮，标上 data-tr-submit
MARK_SUBMIT_JS = """() => {
  const visible = el => !el.disabled && el.getClientRects().length > 0;
  const text = /^(登\\s*录|立即登录|确认登录|login|log\\s*in|sign\\s*in)$/i;
  const value = /登录|login|sign\\s*in/i;
  const hit = Array.from(document.querySelectorAll('button, input[type=submit], a[role=button], div[role=button]'))
    .find(el => visible(el) && (el.tagName === 'INPUT' ? value.test(el.value) : text.test((el.innerText || '').trim())));
  if (!hit) return false;
  hit.setAttribute('data-tr-submit', '1');
  return true;
}"""

# 页面上有没有验证码、二次验证
VERIFICATION_JS = """() => {
  const text = document.body ? document.body.innerText : '';
  if (/验证码|二次验证|两步验证|安全验证|verification code|two-factor|2-step|enter the code/i.test(text)) return true;
  const sel = 'iframe[src*="captcha"], iframe[src*="recaptcha"], iframe[src*="hcaptcha"], iframe[src*="turnstile"],'
    + '[class*="captcha" i], [id*="captcha" i], [class*="geetest" i], input[autocomplete="one-time-code"]';
  return document.querySelector(sel) !== null;
}"""


class JsonCapture:
    """收集页面请求到的、地址里带指定关键词的 JSON 返回。读余额和读模型名单各用各的关键词。"""

    def __init__(self, wallet: WalletConfig, patterns: tuple[str, ...] | None = None) -> None:
        self._patterns = [p.lower() for p in (patterns or wallet.xhr_url_patterns or DEFAULT_URL_PATTERNS)]
        self.payloads: list[tuple[str, object]] = []
        self.skipped: list[str] = []  # 页面请求过、但地址不含关键词所以没收集的接口（只记路径，不含参数）

    def attach(self, page: Page) -> None:
        page.on("response", self._on_response)

    def _on_response(self, response: Response) -> None:
        url = response.url.lower()
        if not any(pattern in url for pattern in self._patterns):
            if "json" in response.headers.get("content-type", "").lower():
                path = urlsplit(response.url).path
                if path not in self.skipped:
                    self.skipped.append(path)
            return
        if "json" not in response.headers.get("content-type", "").lower():
            return
        try:
            payload: Any = response.json()
        except PlaywrightError:
            return  # 响应体拿不到（页面已跳走等），跳过
        self.payloads.append((response.url, payload))
        LOG.debug("收到一个可能用得上的接口：%s", response.url)


def _same_place(current: str, target: str) -> bool:
    """两个地址是不是同一个页面（不看查询参数）。"""
    a, b = urlsplit(current), urlsplit(target)
    return (a.scheme, a.netloc, a.path.rstrip("/")) == (b.scheme, b.netloc, b.path.rstrip("/"))


def looks_logged_out(page: Page, login_url: str) -> bool:
    """页面上有看得见的密码框、跳到了登录地址，或换页后要验证码，就认为还没登录。"""
    try:
        passwords = page.locator("input[type=password]")
        if passwords.count() > 0 and passwords.first.is_visible():
            return True
        current = page.url
    except PlaywrightError:
        return False  # 页面已关闭
    if LOGIN_URL_RE.search(current.lower()) and not LOGIN_URL_RE.search(login_url.lower()):
        return True
    return not _same_place(current, login_url) and needs_verification(page)


def needs_verification(page: Page) -> bool:
    try:
        return bool(page.evaluate(VERIFICATION_JS))
    except PlaywrightError:
        return False


def auto_fill(page: Page, wallet: WalletConfig, username: str, password: str) -> bool:
    """自动填账号密码并提交。找不到表单或填不了返回 False，密码不写日志。"""
    user_sel = wallet.login.get("username_selector")
    pass_sel = wallet.login.get("password_selector") or 'input[type="password"]'
    submit_sel = wallet.login.get("submit_selector")
    try:
        password_box = page.locator(pass_sel).first
        if not password_box.is_visible():
            return False
        if user_sel:
            page.locator(user_sel).first.fill(username, timeout=3000)
        elif page.evaluate(MARK_USERNAME_JS):
            page.locator('[data-tr-username="1"]').first.fill(username, timeout=3000)
        else:
            return False
        password_box.fill(password, timeout=3000)
        if submit_sel:
            page.locator(submit_sel).first.click(timeout=3000)
        elif page.evaluate(MARK_SUBMIT_JS):
            page.locator('[data-tr-submit="1"]').first.click(timeout=3000)
        else:
            password_box.press("Enter")
        LOG.info("%s：已自动填写账号并提交", wallet.id)
        return True
    except PlaywrightError as exc:
        LOG.warning("%s：自动填表没成功（%s），留给人工完成", wallet.id, exc.__class__.__name__)
        return False
