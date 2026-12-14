"""用接口密钥查询模型名单的测试：假的 CC Switch 数据库 + 假的模型接口，不碰本机真实数据。"""

from __future__ import annotations

import json
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from token_runway import api_models, ccswitch, grok_local
from token_runway.config import parse_config
from token_runway.secrets_store import SecretsStore
from token_runway.model_result import ModelListResult
from token_runway.model_store import ModelStore
from token_runway.model_watch import ModelWatcher

FAKE_KEY = "sk-fake-key-for-tests-0000"
MODELS = {"object": "list", "data": [{"id": "m-1", "object": "model"}, {"id": "m-2", "object": "model"}]}


class FakeApi:
    """假的模型接口：记下收到的请求头；first_status 不是 200 时，只认 x-api-key 这种请求头。"""

    def __init__(self, first_status: int = 200) -> None:
        self.first_status = first_status
        self.headers_seen: list[dict[str, str]] = []
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def __enter__(self) -> "FakeApi":
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()

    @property
    def base_url(self) -> str:
        host, port = self._server.server_address
        return f"http://{host}:{port}"

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        api = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 —— 基类规定的方法名
                headers = {name.lower(): value for name, value in self.headers.items()}
                api.headers_seen.append(headers)
                ok = api.first_status == 200 or "x-api-key" in headers
                body = json.dumps(MODELS if ok else {"error": "no"}).encode("utf-8")
                self.send_response(200 if ok else api.first_status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: object) -> None:
                return

        return Handler


def make_ccswitch_db(path: Path, base_url: str) -> Path:
    """假的 CC Switch 数据库：一条 Claude 类配置、一条 Grok Build 类配置（密钥写在一段文本里）、一条没有密钥的。"""
    db = path / "cc-switch.db"
    text_config = f'name="x"\nbase_url = "{base_url}"\napi_key = "{FAKE_KEY}"\n'
    providers = [
        ("b.ai", "claude", {"env": {"ANTHROPIC_BASE_URL": base_url, "ANTHROPIC_AUTH_TOKEN": FAKE_KEY,
                                    "CLAUDE_CODE_MAX_OUTPUT_TOKENS": "32000"}}),
        ("b.ai build", "grokbuild", {"config": text_config}),
        ("没有密钥的", "claude", {"env": {"ANTHROPIC_BASE_URL": "https://none.example"}}),
    ]
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE providers (id INTEGER PRIMARY KEY, name TEXT, app_type TEXT, settings_config TEXT)")
        conn.executemany("INSERT INTO providers (name, app_type, settings_config) VALUES (?, ?, ?)",
                         [(name, kind, json.dumps(config)) for name, kind, config in providers])
    return db


def test_ccswitch_sources_are_read_with_keys(tmp_path):
    db = make_ccswitch_db(tmp_path, "https://api.example.test")
    sources = ccswitch.load_sources(db)
    assert [source.name for source in sources] == ["b.ai", "b.ai build"]
    assert all(source.host == "api.example.test" and source.api_key == FAKE_KEY for source in sources)
    assert ccswitch.find_source("api.example", db).name == "b.ai"
    assert ccswitch.find_source("nothing", db) is None
    assert ccswitch.load_sources(tmp_path / "不存在.db") == []


def test_models_are_fetched_with_the_key():
    with FakeApi() as api:
        result = api_models.fetch_models(api.base_url, FAKE_KEY)
        assert api.headers_seen[0]["authorization"] == f"Bearer {FAKE_KEY}"
    assert (result.status, result.models) == ("ok", ["m-1", "m-2"])


def test_other_key_header_is_tried_when_the_first_is_refused():
    with FakeApi(first_status=401) as api:
        result = api_models.fetch_models(api.base_url, FAKE_KEY)
        assert "x-api-key" not in api.headers_seen[0] and api.headers_seen[1]["x-api-key"] == FAKE_KEY
    assert result.status == "ok"


def test_errors_do_not_expose_the_key():
    with FakeApi(first_status=500) as api:
        result = api_models.fetch_models(api.base_url, FAKE_KEY)
        assert (result.status, result.message) == ("error", "接口返回 HTTP 500")
    refused = api_models.fetch_models("http://127.0.0.1:1/v1", FAKE_KEY)
    assert refused.status == "error" and FAKE_KEY not in refused.message


def test_watcher_uses_the_key_and_does_not_open_a_browser(tmp_path):
    with FakeApi() as api:
        db = make_ccswitch_db(tmp_path, api.base_url)
        host = api.base_url.split("//")[1]
        models = ModelStore(tmp_path / "models.json")
        config = parse_config({"ccswitch_db": str(db), "wallets": [
            {"id": "b-ai", "title": "b.ai", "login_url": "https://b.example/", "api_host": host}]})

        def reader_factory():  # 有密钥时不应该打开浏览器
            raise AssertionError("不应该打开浏览器")

        ModelWatcher(config, models, reader_factory, lambda: [], lambda t, x: True, lambda: None).refresh_once()
        record = models.get("web:b-ai")
    assert (record.names, record.source) == (["m-1", "m-2"], "接口")


def test_grok_uses_the_local_login(tmp_path, monkeypatch):
    auth = tmp_path / "auth.json"
    auth.write_text(json.dumps({"x": {"key": "fake-local-grok-token", "oidc_issuer": "https://auth.x.ai",
                                      "expires_at": "2099-01-01T00:00:00Z"}}), encoding="utf-8")
    monkeypatch.setattr(grok_local, "default_auth_file", lambda: auth)
    asked = []

    def fake_fetch(base_url, token):
        asked.append((base_url, token))
        return api_models.ApiResult("ok", models=["grok-4", "grok-4-fast"])

    monkeypatch.setattr("token_runway.model_watch.fetch_models", fake_fetch)
    models = ModelStore(tmp_path / "models.json")
    config = parse_config({"use_ccswitch": False, "wallets": [
        {"id": "grok", "title": "Grok", "login_url": "https://g.example/", "window": "weekly"}]})
    ModelWatcher(config, models, lambda: None, lambda: [], lambda t, x: True, lambda: None).refresh_once()
    assert asked == [(grok_local.XAI_API, "fake-local-grok-token")]
    assert models.get("web:grok").names == ["grok-4", "grok-4-fast"]


def test_expired_grok_login_is_reported(tmp_path, monkeypatch):
    auth = tmp_path / "auth.json"
    auth.write_text(json.dumps({"x": {"key": "expired", "oidc_issuer": "https://auth.x.ai",
                                      "expires_at": "2000-01-01T00:00:00Z"}}), encoding="utf-8")
    monkeypatch.setattr(grok_local, "default_auth_file", lambda: auth)
    token, note = grok_local.local_token()
    assert token is None and "已过期" in note


def test_without_ccswitch_the_browser_is_used(tmp_path):
    models = ModelStore(tmp_path / "models.json")
    config = parse_config({"use_ccswitch": False, "use_grok_login": False, "wallets": [
        {"id": "b-ai", "title": "b.ai", "login_url": "https://b.example/"}]})

    class Reader:
        def read_models(self, wallet):
            return ModelListResult(wallet.id, "ok", models=["from-page"], source="页面文字")

        def close(self):
            pass

    ModelWatcher(config, models, lambda: Reader(), lambda: [], lambda t, x: True, lambda: None).refresh_once()
    assert models.get("web:b-ai").names == ["from-page"]


def test_grok_weekly_left_is_parsed_from_the_cli_screen():
    from datetime import datetime, timezone
    from token_runway.grok_local import parse_weekly
    screen = "\x1b[2J\x1b[H  目录\x1b[0m\r\n  Weekly limit left: 8% · Grok 4.7 (high)\r\n"
    now = datetime(2026, 12, 11, tzinfo=timezone.utc)
    assert parse_weekly(screen, now).left == 8
    assert parse_weekly("Weekly limit left: 42.5%", now).left == 42.5
    assert parse_weekly("没有这一行", now) is None


def test_grok_balance_is_read_from_the_local_cli_when_there_is_no_web_login(tmp_path):
    from datetime import timedelta
    from token_runway.config import WalletConfig
    from token_runway.reader import BatchReader
    from token_runway.runway import estimate_weekly
    from token_runway.snapshots import Snapshot
    from token_runway.timeutil import now_local

    store = SecretsStore(tmp_path / "secrets.dpapi")
    calls = []

    def weekly_reader():
        calls.append(1)
        from token_runway.grok_local import GrokWeekly
        return GrokWeekly(left=8.0)

    reader = BatchReader(store, grok_cli=True, weekly_reader=weekly_reader)
    wallet = WalletConfig(id="grok", title="Grok", login_url="https://grok.com/dashboard", window="weekly")
    result = reader.read(wallet)
    assert (result.status, result.reading.remaining, result.reading.unit, result.reading.path) == ("ok", 8.0, "%", "Grok Build")
    reader.read(wallet)
    assert len(calls) == 1  # 一个小时之内再读，不再启动 Grok Build
    history = [Snapshot("grok", now_local() - timedelta(days=1), remaining=20, used=80, total=100), Snapshot("grok", now_local(), remaining=8, used=92, total=100)]
    runway = estimate_weekly(history, now_local(), 92, 100, None)  # 没有重置时间：只显示剩余，不估算
    assert runway.daily_drop is None and runway.note == "没有下次重置时间，只显示本周剩余"

    def no_cli():
        return None

    assert BatchReader(store, grok_cli=True, weekly_reader=no_cli).read(wallet).status == "not_found"


def test_login_browser_normal_mode_needs_an_installed_chrome(tmp_path):
    from token_runway.login_browser import LoginBrowser
    missing = LoginBrowser(lambda: None, tmp_path / "profile", None, use_chrome=True, chrome_exe=tmp_path / "没有的chrome.exe")
    assert missing.normal_available() is False and missing.open_normal("https://x.example") is False
    fake_exe = tmp_path / "chrome.exe"
    fake_exe.write_text("", encoding="utf-8")
    fake = LoginBrowser(lambda: None, tmp_path / "profile", None, use_chrome=True, chrome_exe=fake_exe)
    assert fake.normal_available() is True


def test_grok_usage_window_is_parsed_with_its_reset_time():
    from datetime import datetime, timedelta, timezone
    from token_runway.grok_local import parse_weekly
    now = datetime(2026, 12, 11, 16, 0, tzinfo=timezone(timedelta(hours=8)))
    screen = "\r\n Weekly limit (SuperGrok)\r\n Resets: December 14, 11:00\r\n\r\n 92%\r\n Weekly limit left: 8% · Grok 4.7 (high)\r\n"
    weekly = parse_weekly(screen, now)
    assert (weekly.left, weekly.used) == (8, 92)
    assert weekly.resets_at == datetime(2026, 12, 14, 11, 0, tzinfo=timezone(timedelta(hours=8)))
    only_status = parse_weekly("  Weekly limit left: 42% · Grok 4.7\r\n", now)  # 没打开 /usage：只有剩余
    assert (only_status.left, only_status.resets_at) == (42, None)
    assert parse_weekly("什么都没有", now) is None
    next_year = parse_weekly(screen.replace("December 14", "January 3"), datetime(2026, 12, 28, tzinfo=now.tzinfo))
    assert next_year.resets_at.year == 2027  # 已经过去的日期是明年的


def test_grok_weekly_after_reset_reads_zero_used_and_next_reset_time():
    # 周期刚重置：状态行暂时不出现，/usage 窗口里进度条全空、没有已用百分比；0% 也不会显示成「还剩」
    # 真实输出里标题到 Resets 之间隔着进度条和框线（约 320 个字符）
    from datetime import datetime, timedelta, timezone
    from token_runway.grok_local import parse_weekly
    now = datetime(2026, 12, 14, 13, 0, tzinfo=timezone(timedelta(hours=8)))
    boxed = (
        "Weekly limit (SuperGrok)\n"
        + "│\n│\n                                    \n│\n│\n  \n"
        + "░" * 30 + "\n  0%\n│\n│\n  \nResets: December 21, 11:00\n"
    )
    weekly = parse_weekly(boxed, now)
    assert (weekly.left, weekly.used) == (100.0, 0.0)
    assert weekly.resets_at == datetime(2026, 12, 21, 11, 0, tzinfo=now.tzinfo)
    # 状态行还在时按状态行来，不用这个兜底
    both = parse_weekly("Weekly limit left: 61%\n" + boxed, now)
    assert (both.left, both.used) == (61.0, None)
