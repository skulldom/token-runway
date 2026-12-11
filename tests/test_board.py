"""BoardService 的状态测试：用假的读取器，不开浏览器。用量台走假的本机服务。"""

from __future__ import annotations

from datetime import timedelta

import pytest
from fake_desk import FakeDesk

from token_runway.board import BoardService
from token_runway.config import WalletConfig, parse_config
from token_runway.model_store import ModelStore
from token_runway.secrets_store import SecretsStore
from token_runway.snapshots import SnapshotStore
from token_runway.timeutil import now_local
from token_runway.web_extract import Reading
from token_runway.web_result import WebResult

SECRET = "fake-password"
DESK_PAYLOAD = [{"provider": "minimax", "name": "MiniMax Coding Plan",
                 "windows": [{"label": "周", "used": 300, "total": 1000, "reset_in_seconds": 3600}]}]


class FakeReader:
    """按钱包 id 给预设结果，并记下被要求读过的钱包。"""

    def __init__(self, results: dict[str, WebResult]) -> None:
        self.results = results
        self.read_ids: list[str] = []
        self.closed = False

    def read(self, wallet: WalletConfig) -> WebResult:
        self.read_ids.append(wallet.id)
        return self.results[wallet.id]

    def close(self) -> None:
        self.closed = True


def reading(remaining: float, used: float | None = None, total: float | None = None) -> Reading:
    return Reading(remaining=remaining, used=used, total=total, path="fake")


class FakeLogins:
    """代替会弹出浏览器的登录管理，只记下被要求登录的钱包。"""

    def __init__(self) -> None:
        self.started: list[str] = []

    def busy(self, wallet_id: str) -> bool:
        return False

    def start(self, wallet: WalletConfig) -> str:
        self.started.append(wallet.id)
        return ""

    def cancel(self, wallet_id: str) -> None:
        return None


def make_service(
    tmp_path, results: dict[str, WebResult], *ids: str, configured: tuple[str, ...] = ()
) -> tuple[BoardService, FakeReader, FakeLogins]:
    """configured 里的钱包在建看板之前就填好账号。"""
    store = SecretsStore(tmp_path / "secrets.dpapi")
    for wallet_id in configured:
        store.set_credentials(wallet_id, "u", SECRET)
    reader, logins = FakeReader(results), FakeLogins()
    config = parse_config({"wallets": [{"id": i, "title": i, "login_url": f"https://{i}.example/"} for i in ids]})
    service = BoardService(config, store, SnapshotStore(tmp_path / "snapshots.db"), reader_factory=lambda: reader,
                           config_path=tmp_path / "config.json")  # 设置只写进临时目录，不碰本机的真实配置
    service.logins = logins
    return service, reader, logins


def configure(service: BoardService, *ids: str) -> None:
    for wallet_id in ids:
        service.store.set_credentials(wallet_id, "u", SECRET)


def cards(service: BoardService) -> dict[str, dict]:
    return {card["id"]: card for card in service.state()["wallets"]}


def test_first_open_shows_pending_or_unconfigured(tmp_path):
    service, _reader, _logins = make_service(tmp_path, {}, "a", "b", configured=("a",))
    state = service.state()
    assert (cards(service)["a"]["status"], cards(service)["b"]["status"]) == ("pending", "need_credentials")
    assert cards(service)["a"]["has_credentials"] is True
    assert state["desk_configured"] is False
    assert state["refresh_minutes"] == 15


def test_one_failing_wallet_does_not_affect_others(tmp_path):
    results = {
        "a": WebResult("a", "ok", reading=reading(10)),
        "b": WebResult("b", "error", "打不开页面"),
    }
    service, reader, _logins = make_service(tmp_path, results, "a", "b", "c")
    configure(service, "a", "b")
    service.refresh_once()
    state = cards(service)
    assert (state["a"]["status"], state["a"]["remaining"]) == ("ok", 10)
    assert (state["b"]["status"], state["b"]["message"]) == ("error", "打不开页面")
    assert state["c"]["status"] == "need_credentials"
    assert reader.read_ids == ["a", "b"]  # 没填账号的不去读
    assert reader.closed is True


def test_reading_is_saved_as_snapshot(tmp_path):
    results = {"a": WebResult("a", "ok", reading=reading(10, used=2, total=12))}
    service, _reader, _logins = make_service(tmp_path, results, "a")
    configure(service, "a")
    service.refresh_once()
    history = service.snapshots.recent("a", now_local() - timedelta(days=7))
    assert len(history) == 1
    assert (history[0].remaining, history[0].used, history[0].total) == (10, 2, 12)


def test_last_good_value_is_shown_when_this_read_fails(tmp_path):
    service, reader, _logins = make_service(tmp_path, {"a": WebResult("a", "ok", reading=reading(10))}, "a")
    configure(service, "a")
    service.refresh_once()
    reader.results["a"] = WebResult("a", "error", "打不开页面")
    service.refresh_once()
    card = cards(service)["a"]
    assert (card["status"], card["remaining"], card["stale"]) == ("error", 10, True)


def test_login_failed_pauses_until_user_logs_in(tmp_path):
    failure = WebResult("a", "login_failed", "自动登录没成功")
    service, reader, logins = make_service(tmp_path, {"a": failure}, "a", configured=("a",))
    service.refresh_once()
    service.refresh_once()
    assert reader.read_ids == ["a"]  # 登录没成功后不再反复尝试
    service.start_login("a")
    assert logins.started == ["a"]
    service.refresh_once()
    assert reader.read_ids == ["a", "a"]  # 人点了登录之后，恢复自动读取


def test_verification_needed_opens_the_browser_only_once(tmp_path):
    blocked = WebResult("a", "need_verification", "登录需要验证")
    service, _reader, logins = make_service(tmp_path, {"a": blocked}, "a", configured=("a",))
    service.refresh_once()
    service.refresh_once()
    assert logins.started == ["a"]  # 自动弹出一次，之后等人点「登录」，不循环弹


def test_login_progress_and_result_update_the_card(tmp_path):
    service, _reader, _logins = make_service(tmp_path, {}, "a", configured=("a",))
    service._login_progress("a", "请在弹出的浏览器里完成登录")
    assert cards(service)["a"]["status"] == "waiting_login"
    good = WebResult("a", "ok", reading=reading(7))
    service._login_result("a", good)
    assert (cards(service)["a"]["status"], cards(service)["a"]["remaining"]) == ("ok", 7)


def test_forget_clears_everything(tmp_path):
    service, reader, _logins = make_service(tmp_path, {"a": WebResult("a", "ok", reading=reading(10))}, "a")
    configure(service, "a")
    service.refresh_once()
    service.forget("a")
    card = cards(service)["a"]
    assert (card["status"], card["remaining"], card["has_credentials"]) == ("need_credentials", None, False)
    assert service.snapshots.recent("a", now_local() - timedelta(days=7)) == []
    assert service.store.credentials("a") is None


def test_unconfigured_desk_is_reported(tmp_path):
    service, _reader, _logins = make_service(tmp_path, {}, "a")
    service.refresh_once()
    state = service.state()
    assert (state["desk_configured"], state["desk_error"]) == (False, "还没有填写用量台地址")


def test_desk_is_read_from_configured_address(tmp_path):
    service, _reader, _logins = make_service(tmp_path, {}, "a")
    with FakeDesk(DESK_PAYLOAD) as desk:
        service.set_desk_url(desk.base_url)
        service.refresh_once()
    state = service.state()
    assert state["desk_error"] is None
    assert state["providers"][0]["name"] == "MiniMax Coding Plan"
    assert state["providers"][0]["windows"][0]["ratio"] == pytest.approx(0.7)


def test_unreachable_desk_is_reported_without_address(tmp_path):
    service, _reader, _logins = make_service(tmp_path, {}, "a")
    service.set_desk_url("http://127.0.0.1:1")
    service.refresh_once()
    state = service.state()
    assert state["desk_configured"] is True
    assert state["desk_error"] and "127.0.0.1" not in state["desk_error"]
    assert state["providers"] == []


def test_desk_url_must_be_http(tmp_path):
    service, _reader, _logins = make_service(tmp_path, {}, "a")
    with pytest.raises(ValueError):
        service.set_desk_url("192.0.2.10:9000")


def test_model_info_on_cards_follows_the_model_store(tmp_path):
    store = SecretsStore(tmp_path / "secrets.dpapi")
    store.set_credentials("a", "u", SECRET)
    models = ModelStore(tmp_path / "models.json")
    reader = FakeReader({"a": WebResult("a", "ok", reading=reading(10))})
    config = parse_config({"wallets": [{"id": "a", "title": "a", "login_url": "https://a.example/"}]})
    woken: list[str] = []
    service = BoardService(config, store, SnapshotStore(tmp_path / "snapshots.db"),
                           reader_factory=lambda: reader, model_store=models)
    service.logins = FakeLogins()
    service.on_login = woken.append
    assert service.state()["wallets"][0]["models"] is None  # 还没查过，卡片上不显示
    service.refresh_once()
    assert woken == ["a"]  # 第一次读到余额，提醒去查这个网站的模型名单
    models.succeed("web:a", ["glm-4.6"], "接口", now_local())
    service.reload_models()
    assert service.state()["wallets"][0]["models"]["names"] == ["glm-4.6"]
    woken.clear()
    service.refresh_once()
    assert woken == ["a"]  # 每次读到余额都会通知一次；要不要真的去查，由模型查询按间隔决定
    service.forget("a")
    assert models.get("web:a").names == []  # 清除账号时，名单记录一并删掉


def test_desk_cards_keep_model_info_across_balance_refreshes(tmp_path):
    with FakeDesk(DESK_PAYLOAD) as desk:
        store = SecretsStore(tmp_path / "secrets.dpapi")
        store.set_usage_desk_url(desk.base_url)
        models = ModelStore(tmp_path / "models.json")
        models.fail("desk:minimax", "not_provided", "用量台没给模型", now_local())
        config = parse_config({"wallets": [{"id": "none", "title": "没有账号的", "login_url": "https://none.example/"}]})
        service = BoardService(config, store, SnapshotStore(tmp_path / "snapshots.db"),
                               reader_factory=lambda: FakeReader({}), model_store=models)
        service.refresh_once()
        assert service.state()["providers"][0]["models"]["message"] == "用量台没给模型"
        service.refresh_once()  # 15 分钟一次的余额刷新不应该把模型信息冲掉
        assert service.state()["providers"][0]["models"]["message"] == "用量台没给模型"
        store.set_usage_desk_url("http://127.0.0.1:1")  # 用量台连不上了
        service.refresh_once()
        assert service.state()["providers"] == []
        service.reload_models()  # 之后模型名单有更新，也不能把旧卡片带回来
        assert service.state()["providers"] == []


def test_a_reachable_desk_makes_the_model_query_follow_at_once(tmp_path):
    from token_runway.model_watch import DESK_UNREACHABLE
    with FakeDesk(DESK_PAYLOAD) as desk:
        store = SecretsStore(tmp_path / "secrets.dpapi")
        store.set_usage_desk_url(desk.base_url)
        models = ModelStore(tmp_path / "models.json")
        models.fail("desk:minimax", "failed", DESK_UNREACHABLE, now_local())
        config = parse_config({"wallets": [{"id": "none", "title": "没有账号的", "login_url": "https://none.example/"}]})
        service = BoardService(config, store, SnapshotStore(tmp_path / "snapshots.db"),
                               reader_factory=lambda: FakeReader({}), model_store=models)
        asked: list[str] = []

        def check_models() -> None:  # 真实的模型查询会把记录更新掉
            asked.append("补查")
            models.fail("desk:minimax", "not_provided", "用量台没给模型", now_local())

        service.on_desk_changed = check_models
        service.refresh_once()  # 用量台读成功了，而模型那边的记录还写着「没读到用量台」
        assert asked == ["补查"]
        service.refresh_once()  # 之后是正常的余额刷新，不需要再提醒
        assert asked == ["补查"]


def test_a_desk_provider_can_be_hidden(tmp_path):
    from fake_desk import FakeDesk
    from test_usage_desk import REAL_DESK
    with FakeDesk(REAL_DESK) as desk:
        store = SecretsStore(tmp_path / "secrets.dpapi")
        store.set_usage_desk_url(desk.base_url)
        config = parse_config({"desk_hidden": ["ant"], "wallets": [{"id": "none", "title": "x", "login_url": "https://x.example/"}]})
        service = BoardService(config, store, SnapshotStore(tmp_path / "snapshots.db"), reader_factory=lambda: FakeReader({}))
        service.refresh_once()
        assert [p["name"] for p in service.state()["providers"]] == ["MiniMax Coding Plan", "智谱 GLM Coding Plan", "火山方舟 Coding Plan"]
        assert service.state()["providers"][0]["windows"][0]["ratio"] == pytest.approx(0.53)


def test_hiding_relay_cards_is_remembered_in_the_local_config(tmp_path):
    import json

    from token_runway.config import save_setting
    service, _reader, _logins = make_service(tmp_path, {}, "a")
    config_path = service._config_path  # 这条测试用的就是临时目录里的配置文件
    config_path.write_text('{"refresh_minutes": 20, "wallets": [{"id": "a", "login_url": "https://a.example/"}]}',
                           encoding="utf-8")
    assert service.state()["hide_wallets"] is False
    service.set_hide_wallets(True)
    assert service.state()["hide_wallets"] is True
    saved = json.loads(config_path.read_text(encoding="utf-8"))  # 记到了本机配置里，别的设置没动
    assert saved["hide_wallets"] is True and saved["refresh_minutes"] == 20 and len(saved["wallets"]) == 1
    save_setting("refresh_minutes", 20, config_path)  # 只改一项时其它项原样保留
    service.set_hide_wallets(False)
    assert json.loads(config_path.read_text(encoding="utf-8"))["hide_wallets"] is False
