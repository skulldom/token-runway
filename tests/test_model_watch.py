"""模型名单查询安排的测试。每条对应二期计划「做到哪算完」里的一条。不打开浏览器，不发真的通知。"""

from __future__ import annotations

from datetime import timedelta

import pytest

from token_runway.config import parse_config
from token_runway.model_result import ModelListResult
from token_runway.model_store import ModelStore
from token_runway.model_watch import ModelWatcher
from token_runway.timeutil import now_local
from token_runway.usage_desk import KNOWN_PROVIDERS, UsageDeskError, UsageProvider, UsageWindow

DAY = timedelta(days=1)
HOUR = timedelta(hours=1)
WALLET = {"id": "b-ai", "title": "b.ai", "login_url": "https://b.example/"}


class FakeReader:
    def __init__(self, result: ModelListResult) -> None:
        self.result = result
        self.calls = 0
        self.closed = 0

    def read_models(self, wallet) -> ModelListResult:
        self.calls += 1
        return self.result

    def close(self) -> None:
        self.closed += 1


def desk(models: list[str] | None = None, ok: bool = True) -> list[UsageProvider]:
    providers = []
    for key, name in [("minimax", "MiniMax Coding Plan"), ("ant", "蚂蚁数科 Coding Plan")]:
        provider = UsageProvider(key, name, ok=ok, windows=[UsageWindow("周", 1, 10, 0.9)])
        provider.models = models or []
        providers.append(provider)
    return providers


def make(tmp_path, result: ModelListResult | None = None, desk_result=None, desk_error: Exception | None = None):
    models = ModelStore(tmp_path / "models.json")
    reader = FakeReader(result or ModelListResult("b-ai", "not_found", "这次没读到模型"))
    toasts: list[tuple[str, str]] = []
    config = parse_config({"use_ccswitch": False, "use_grok_login": False, "wallets": [WALLET]})

    def read_desk():
        if desk_error is not None:
            raise desk_error
        return desk_result if desk_result is not None else desk()

    watcher = ModelWatcher(
        config, models, reader_factory=lambda: reader, desk_reader=read_desk,
        notify=lambda title, text: toasts.append((title, text)) or True, on_change=lambda: None,
    )
    return watcher, models, reader, toasts


def test_1_first_successful_query_only_sets_a_baseline(tmp_path):
    result = ModelListResult("b-ai", "ok", models=["glm-4.6", "glm-4.5"], source="接口")
    watcher, models, _reader, toasts = make(tmp_path, result, desk_result=desk(["abab-7"]))
    assert watcher.refresh_once() == []
    assert toasts == []  # 第一次不把全部模型都报成新增
    record = models.get("web:b-ai")
    assert (record.baseline, record.names) == (True, ["glm-4.6", "glm-4.5"])
    assert models.get("desk:minimax").baseline is True


def test_2_a_new_model_shows_on_the_card_and_in_a_notification(tmp_path, monkeypatch):
    result = ModelListResult("b-ai", "ok", models=["glm-4.6"], source="接口")
    watcher, models, reader, toasts = make(tmp_path, result, desk_result=desk(["abab-7"]))
    watcher.refresh_once()
    monkeypatch.setattr("token_runway.model_watch.now_local", lambda: now_local() + DAY)  # 第二天
    reader.result = ModelListResult("b-ai", "ok", models=["glm-4.6", "glm-5"], source="接口")
    changes = watcher.refresh_once()
    assert [(c.added, c.removed) for c in changes] == [(["glm-5"], [])]
    assert toasts == [("b.ai", "新增 1 个模型：glm-5")]
    assert models.get("web:b-ai").added == ["glm-5"]  # 卡片上显示的就是这个名字
    assert models.get("desk:minimax").added == []  # 用量台的名单没变


def test_3_the_same_change_is_notified_only_once(tmp_path, monkeypatch):
    clock = {"now": now_local()}
    monkeypatch.setattr("token_runway.model_watch.now_local", lambda: clock["now"])
    result = ModelListResult("b-ai", "ok", models=["glm-4.6"], source="接口")
    watcher, models, reader, toasts = make(tmp_path, result)
    watcher.refresh_once()
    clock["now"] += DAY
    reader.result = ModelListResult("b-ai", "ok", models=["glm-4.6", "glm-5"], source="接口")
    watcher.refresh_once()
    assert len(toasts) == 1
    clock["now"] += DAY
    watcher.refresh_once()  # 第二天再查，名单没再变
    assert len(toasts) == 1
    monkeypatch.setattr("token_runway.model_watch.now_local", lambda: clock["now"])  # 关掉再打开
    reopened, _models, _reader, reopened_toasts = make(tmp_path, reader.result)
    reopened.refresh_once()
    assert reopened_toasts == []  # 同一次变化不再通知


def test_4_failed_query_keeps_the_old_list_and_reports_nothing(tmp_path, monkeypatch):
    result = ModelListResult("b-ai", "ok", models=["glm-4.6", "glm-4.5"], source="接口")
    watcher, models, reader, toasts = make(tmp_path, result)
    watcher.refresh_once()
    monkeypatch.setattr("token_runway.model_watch.now_local", lambda: now_local() + DAY)
    reader.result = ModelListResult("b-ai", "not_found", "这次没读到模型")
    assert watcher.refresh_once() == []
    record = models.get("web:b-ai")
    assert (record.names, record.added, record.removed, record.state) == (["glm-4.6", "glm-4.5"], [], [], "not_found")
    assert toasts == []  # 不报「全部下架」


def test_4b_desk_outage_keeps_the_old_list(tmp_path, monkeypatch):
    result = ModelListResult("b-ai", "ok", models=["glm-4.6"], source="接口")
    watcher, models, _reader, toasts = make(tmp_path, result, desk_result=desk(["abab-7"]))
    watcher.refresh_once()
    monkeypatch.setattr("token_runway.model_watch.now_local", lambda: now_local() + DAY)
    watcher._desk_reader = lambda: (_ for _ in ()).throw(UsageDeskError("连不上用量台（ConnectionError）"))
    watcher.refresh_once()
    record = models.get("desk:minimax")
    assert (record.names, record.removed, record.message) == (["abab-7"], [], "这次没读到用量台")
    assert toasts == []


def test_5_desk_without_models_says_so_and_keeps_balances(tmp_path):
    result = ModelListResult("b-ai", "ok", models=["glm-4.6"], source="接口")
    watcher, models, _reader, _toasts = make(tmp_path, result, desk_result=desk())
    watcher.refresh_once()
    record = models.get("desk:minimax")
    assert (record.state, record.message, record.names) == ("not_provided", "用量台没给模型", [])
    assert watcher._desk_reader()[0].windows[0].remaining_ratio == pytest.approx(0.9)  # 余额照常读得到


def test_6_model_query_does_not_follow_every_balance_refresh(tmp_path):
    result = ModelListResult("b-ai", "ok", models=["glm-4.6"], source="接口")
    watcher, _models, reader, _toasts = make(tmp_path, result, desk_result=desk())
    watcher.refresh_once()
    for _ in range(5):  # 余额一天里会刷新很多次；模型查询只在到期时才做
        watcher.refresh_once()
    assert reader.calls == 1


def test_page_without_a_model_list_is_not_reopened_every_half_hour(tmp_path, monkeypatch):
    # 计划写的是每天一次：页面上找不到名单的网站，不要每半小时就重开一次浏览器
    clock = {"now": now_local()}
    monkeypatch.setattr("token_runway.model_watch.now_local", lambda: clock["now"])
    watcher, _models, reader, _toasts = make(tmp_path, ModelListResult("b-ai", "not_found", "这次没读到模型"))
    watcher.refresh_once()
    clock["now"] += HOUR
    watcher.refresh_once()
    assert reader.calls == 1
    clock["now"] += DAY
    watcher.refresh_once()
    assert reader.calls == 2  # 第二天再查一次


def test_page_error_is_retried_after_a_while(tmp_path, monkeypatch):
    clock = {"now": now_local()}
    monkeypatch.setattr("token_runway.model_watch.now_local", lambda: clock["now"])
    watcher, _models, reader, _toasts = make(tmp_path, ModelListResult("b-ai", "error", "打不开页面"))
    watcher.refresh_once()
    clock["now"] += HOUR
    watcher.refresh_once()
    assert reader.calls == 2  # 页面打不开属于临时故障，半小时后重试


def test_notification_that_cannot_be_sent_is_tried_again_later(tmp_path):
    models = ModelStore(tmp_path / "models.json")
    models.succeed("web:b-ai", ["glm-4.6"], "接口", now_local())
    models.succeed("web:b-ai", ["glm-4.6", "glm-5"], "接口", now_local() + DAY)
    toasts: list[tuple[str, str]] = []
    config = parse_config({"use_ccswitch": False, "use_grok_login": False, "wallets": [WALLET]})
    reader = FakeReader(ModelListResult("b-ai", "ok", models=["glm-4.6", "glm-5"], source="接口"))
    broken = ModelWatcher(config, models, lambda: reader, desk, lambda title, text: False, lambda: None)
    broken.refresh_once()
    assert toasts == [] and models.pending() == ["web:b-ai"]
    working = ModelWatcher(config, models, lambda: reader, desk,
                           lambda title, text: toasts.append((title, text)) or True, lambda: None)
    working.refresh_once()
    assert toasts == [("b.ai", "新增 1 个模型：glm-5")] and models.pending() == []  # 补发时标题仍是网站名


def test_logging_in_triggers_an_immediate_model_query(tmp_path):
    # 刚打开看板时，模型查询可能比登录先跑：先记下「还没登录」，登录完成后要马上补查，不等 30 分钟
    watcher, models, reader, _toasts = make(tmp_path, ModelListResult("b-ai", "no_session", "登录后才能读模型名单"))
    watcher.refresh_once()
    assert models.get("web:b-ai").state == "no_session"
    reader.result = ModelListResult("b-ai", "ok", models=["glm-4.6"], source="接口")
    assert watcher._due("web:b-ai", now_local()) is False  # 没有登录事件时，仍然按重试间隔等
    watcher.wake("b-ai")  # 余额那边读到余额，说明已经登录
    watcher.refresh_once()
    assert models.get("web:b-ai").names == ["glm-4.6"]


def test_login_event_does_not_force_a_query_that_already_succeeded(tmp_path):
    result = ModelListResult("b-ai", "ok", models=["glm-4.6"], source="接口")
    watcher, _models, reader, _toasts = make(tmp_path, result)
    watcher.refresh_once()
    watcher.wake("b-ai")
    watcher.refresh_once()
    assert reader.calls == 1  # 已经读到了名单，登录事件不会让它再查一次


def test_a_login_during_a_query_round_is_not_lost(tmp_path):
    # 查询线程刚算完「这一轮要查哪些」时，余额那边正好读到余额、要求补查：这个要求不能被这一轮清掉
    result = ModelListResult("b-ai", "no_session", "登录后才能读模型名单")
    watcher, models, reader, _toasts = make(tmp_path, result)
    watcher.refresh_once()
    real_due = watcher._due
    seen: list[str] = []

    def due_then_login(key, now):
        answer = real_due(key, now)
        if key not in seen:  # 这一轮刚看完这个网站，登录就发生了
            seen.append(key)
            reader.result = ModelListResult("b-ai", "ok", models=["glm-4.6"], source="接口")
            watcher.wake("b-ai")
        return answer

    watcher._due = due_then_login
    watcher.refresh_once()  # 这一轮查的时候还没登录，结果仍是「还没登录」
    assert models.get("web:b-ai").state == "no_session"
    watcher.refresh_once()  # 补查的要求还在，下一轮马上查
    assert models.get("web:b-ai").names == ["glm-4.6"]


def test_clearing_the_account_during_a_model_read_keeps_the_list_cleared(tmp_path):
    models = ModelStore(tmp_path / "models.json")
    config = parse_config({"use_ccswitch": False, "use_grok_login": False, "wallets": [WALLET]})

    class SlowReader:
        def read_models(self, wallet):
            models.forget("web:b-ai")  # 读取还在进行的时候，用户清除了账号
            return ModelListResult("b-ai", "ok", models=["glm-4.6"], source="接口")

        def close(self) -> None:
            pass

    watcher = ModelWatcher(config, models, lambda: SlowReader(), desk, lambda t, x: True, lambda: None)
    watcher.refresh_once()
    assert models.get("web:b-ai").names == []  # 清除之后读完的结果不写回


def test_a_notification_that_cannot_be_sent_is_still_sent_the_next_day(tmp_path, monkeypatch):
    clock = {"now": now_local()}
    monkeypatch.setattr("token_runway.model_watch.now_local", lambda: clock["now"])
    models = ModelStore(tmp_path / "models.json")
    models.succeed("web:b-ai", ["glm-4.6"], "接口", clock["now"])
    config = parse_config({"use_ccswitch": False, "use_grok_login": False, "wallets": [WALLET]})
    changed = ModelListResult("b-ai", "ok", models=["glm-4.6", "glm-5"], source="接口")
    toasts: list[str] = []
    broken = ModelWatcher(config, models, lambda: FakeReader(changed), desk, lambda t, x: False, lambda: None)
    clock["now"] += DAY
    broken.refresh_once()
    assert toasts == [] and models.pending() == ["web:b-ai"]
    clock["now"] += DAY   # 第二天名单没有再变
    working = ModelWatcher(config, models, lambda: FakeReader(changed), desk,
                           lambda t, x: toasts.append(x) or True, lambda: None)
    working.refresh_once()
    assert toasts == ["新增 1 个模型：glm-5"]   # 那条没发出去的通知补上了


def test_desk_cards_are_checked_again_as_soon_as_the_desk_is_reachable(tmp_path, monkeypatch):
    clock = {"now": now_local()}
    monkeypatch.setattr("token_runway.model_watch.now_local", lambda: clock["now"])
    models = ModelStore(tmp_path / "models.json")
    for provider, _name, _words in KNOWN_PROVIDERS:  # 四家上次都没读到，而且刚查过
        models.fail(f"desk:{provider}", "failed", "这次没读到用量台", clock["now"])
    config = parse_config({"use_ccswitch": False, "use_grok_login": False, "wallets": [WALLET]})
    reader = FakeReader(ModelListResult("b-ai", "no_session"))
    reachable = lambda: [UsageProvider("minimax", "MiniMax Coding Plan", models=["abab-6.5"])]
    watcher = ModelWatcher(config, models, lambda: reader, reachable, lambda t, x: True, lambda: None)
    watcher.refresh_once()  # 刚查过没多久：按重试间隔，这时候不查用量台
    assert models.get("desk:minimax").state == "failed"
    watcher.check_desk_soon()  # 余额那边刚读到用量台
    watcher.refresh_once()
    assert models.get("desk:minimax").names == ["abab-6.5"]  # 不用等 30 分钟


def test_only_the_desk_providers_that_are_due_are_checked(tmp_path, monkeypatch):
    clock = {"now": now_local()}
    monkeypatch.setattr("token_runway.model_watch.now_local", lambda: clock["now"])
    models = ModelStore(tmp_path / "models.json")
    for provider, _name, _words in KNOWN_PROVIDERS:  # 四家半小时前都没读到用量台
        models.fail(f"desk:{provider}", "failed", "这次没读到用量台", clock["now"])
    for provider, _name, _words in KNOWN_PROVIDERS[:3]:  # 其中三家十分钟前刚查到
        models.succeed(f"desk:{provider}", ["m-1"], "用量台快照", clock["now"] + timedelta(minutes=20))
    clock["now"] += timedelta(minutes=40)
    provider = UsageProvider(KNOWN_PROVIDERS[3][0], "第四家", ok=False, error="密钥无效")
    ModelWatcher(parse_config({"use_ccswitch": False, "use_grok_login": False, "wallets": [WALLET]}), models, lambda: FakeReader(ModelListResult("b-ai", "no_session")),
                 lambda: [provider], lambda t, x: True, lambda: None).refresh_once()
    for index in range(3):
        assert models.get(f"desk:{KNOWN_PROVIDERS[index][0]}").attempted_at.startswith(  # 没到期的三家没有被重查
            (clock["now"] - timedelta(minutes=20)).isoformat(timespec="seconds")[:16])
