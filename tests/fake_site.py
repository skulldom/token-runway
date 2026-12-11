"""假的网站：登录页、余额接口、纯文字余额页、验证码页。测试用，不联网。

流程：/dashboard 没登录就跳 /login；登录成功写 sid Cookie；之后余额接口才给数据。
"""

from __future__ import annotations

import json
import secrets as random_secret
import threading
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

LOGIN_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>登录</title></head><body>
<h1>登录</h1>
<form id="f">
  <input name="username" type="text" placeholder="邮箱">
  <input name="password" type="password">
  <button type="submit">登录</button>
</form>
<p id="msg"></p>
<script>
document.getElementById('f').addEventListener('submit', async (e) => {
  e.preventDefault();
  const r = await fetch('/api/login', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({username: e.target.username.value, password: e.target.password.value})});
  const d = await r.json();
  const next = new URLSearchParams(location.search).get('next');
  if (r.ok) location.href = d.next || next || '/dashboard'; else document.getElementById('msg').textContent = '账号或密码错误';
});
</script></body></html>"""

DASHBOARD_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>控制台</title></head><body>
<h1>控制台</h1><div id="out">加载中</div>
<script>
fetch('%s').then(r => r.json()).then(() => { document.getElementById('out').textContent = '加载完成'; });
</script></body></html>"""

TEXT_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>账户</title></head><body>
<div>账户余额 $8.25</div><div>到期时间 2026年12月31日</div></body></html>"""

VERIFY_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>安全验证</title></head><body>
<h1>安全验证</h1><p>请输入验证码</p>%s</body></html>"""

AUTO_PASS = """<script>setTimeout(async () => {
  await fetch('/api/verify-done'); location.href = '/dashboard'; }, %d);</script>"""

AUTO_LOGIN = """<script>
setTimeout(() => {
  const form = document.getElementById('f');
  form.username.value = 'u@example.com'; form.password.value = %r;
  form.dispatchEvent(new Event('submit', {cancelable: true}));
}, %d);</script>"""

VERIFY_ON_DEMAND = """<script>
const timer = setInterval(async () => {
  if (!(await (await fetch('/api/verify-status')).json()).ok) return;
  clearInterval(timer);
  await fetch('/api/verify-done'); location.href = '/dashboard';
}, 500);</script>"""

# 模型列表页：页面自己请求 /api/models（OpenAI 风格的名单）
MODELS_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>模型</title></head><body>
<h1>模型列表</h1><div id="out">加载中</div>
<script>
fetch('/api/models').then(r => r.json()).then(d => {
  document.getElementById('out').innerHTML = d.data.map(m => '<p>' + m.id + '</p>').join('');
});
</script></body></html>"""

# 没有接口、只在页面上把模型名一行一个列出来的页面
MODELS_TEXT_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>模型</title></head><body>
<h1>可用模型</h1><p>glm-4.6</p><p>gpt-5.2</p><p>版本 v1.2.3</p></body></html>"""


class FakeSite:
    """用 with 打开；base_url 是它的地址。"""

    def __init__(self) -> None:
        self.password = "correct-horse"
        self.login_attempts: list[tuple[str, str]] = []
        self.sessions: set[str] = set()
        self.require_verification = False
        self.auto_pass_verification = False
        self.auto_pass_delay_ms = 3000  # 假装人过多久通过验证
        self.auto_login_delay_ms = 0  # 大于 0 时，登录页自己完成登录
        self.pass_on_demand = False  # 验证页反复询问「验证通过了吗」，由测试决定什么时候通过
        self.verification_passed = False
        self.balance: Any = {"code": 0, "data": {"balance": 12.5, "currency": "USD"}}
        self.grok_quota: Any = {
            "weeklyQuota": {"used": 120, "limit": 500, "resetsAt": "2026-12-15T10:00:00Z"},
            "prepaidBalance": {"balance": 20.5, "currency": "USD"},
            "monthlyBilling": {"used": 999, "limit": 1000},
        }
        self.models: Any = {"object": "list", "data": [{"id": "fake-model-1", "object": "model"},
                                                       {"id": "fake-model-2", "object": "model"}]}
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        host, port = self._server.server_address
        return f"http://{host}:{port}"

    def __enter__(self) -> "FakeSite":
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        site = self

        class Handler(BaseHTTPRequestHandler):
            def _sid(self) -> str | None:
                cookie = SimpleCookie(self.headers.get("Cookie", ""))
                return cookie["sid"].value if "sid" in cookie else None

            def _logged_in(self) -> bool:
                return self._sid() in site.sessions

            def _send(self, body: str, content_type: str = "text/html; charset=utf-8",
                      cookie: str | None = None, status: int = 200) -> None:
                raw = body.encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(raw)))
                if cookie:
                    self.send_header("Set-Cookie", cookie)
                self.end_headers()
                self.wfile.write(raw)

            def _json(self, payload: Any, cookie: str | None = None, status: int = 200) -> None:
                self._send(json.dumps(payload), "application/json; charset=utf-8", cookie, status)

            def _redirect(self, location: str) -> None:
                self.send_response(302)
                self.send_header("Location", location)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_GET(self) -> None:  # noqa: N802 —— 基类规定的方法名
                path = urlsplit(self.path).path
                if path in ("/", "/dashboard", "/grok", "/text-only", "/models", "/models-text"):
                    if not self._logged_in():
                        self._redirect("/login?next=" + path)  # 登录后回到原来要去的页面
                        return
                    if path == "/text-only":
                        self._send(TEXT_PAGE)
                    elif path == "/models":
                        self._send(MODELS_PAGE)
                    elif path == "/models-text":
                        self._send(MODELS_TEXT_PAGE)
                    else:
                        self._send(DASHBOARD_PAGE % ("/api/grok/quota" if path == "/grok" else "/api/wallet/balance"))
                elif path == "/login":
                    page = LOGIN_PAGE
                    if site.auto_login_delay_ms:  # 页面自己完成登录，相当于人在窗口里点了第三方账号的授权
                        page = LOGIN_PAGE.replace("</body>", AUTO_LOGIN % (site.password, site.auto_login_delay_ms) + "</body>")
                    self._send(page)
                elif path == "/verify":
                    script = (AUTO_PASS % site.auto_pass_delay_ms if site.auto_pass_verification
                              else VERIFY_ON_DEMAND if site.pass_on_demand else "")
                    self._send(VERIFY_PAGE % script)
                elif path == "/api/models":
                    if not self._logged_in():
                        self._json({"error": "unauthorized"}, status=401)
                        return
                    self._json(site.models)
                elif path in ("/api/wallet/balance", "/api/grok/quota"):
                    if not self._logged_in():
                        self._json({"error": "unauthorized"}, status=401)
                        return
                    self._json(site.grok_quota if path.endswith("quota") else site.balance)
                elif path == "/api/verify-status":
                    self._json({"ok": site.verification_passed})
                elif path == "/api/verify-done":
                    sid = random_secret.token_hex(8)
                    site.sessions.add(sid)
                    self._json({"ok": True}, cookie=f"sid={sid}; Path=/")
                else:
                    self.send_error(404)

            def do_POST(self) -> None:  # noqa: N802 —— 基类规定的方法名
                if urlsplit(self.path).path != "/api/login":
                    self.send_error(404)
                    return
                length = int(self.headers.get("Content-Length") or 0)
                data = json.loads(self.rfile.read(length) or b"{}")
                username, password = str(data.get("username")), str(data.get("password"))
                site.login_attempts.append((username, password))
                if password != site.password:
                    self._json({"ok": False}, status=401)
                elif site.require_verification:
                    self._json({"ok": True, "next": "/verify"})
                else:
                    sid = random_secret.token_hex(8)
                    site.sessions.add(sid)
                    self._json({"ok": True}, cookie=f"sid={sid}; Path=/")

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002 —— 基类签名
                return  # 不往控制台刷访问日志

        return Handler
