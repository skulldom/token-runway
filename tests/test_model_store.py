"""模型名单存储的测试：基线、新增、下架、没读到时保留旧名单。"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from token_runway import model_store
from token_runway.model_store import FAILED, NOT_PROVIDED, OK, ModelStore

TZ = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 11, 10, 0, tzinfo=TZ)
LATER = NOW + timedelta(days=1)


def test_first_read_only_sets_a_baseline(tmp_path):
    store = ModelStore(tmp_path / "models.json")
    record = store.succeed("a", ["glm-4.6", "glm-4.5"], "接口", NOW)
    assert (record.baseline, record.added, record.removed) == (True, [], [])
    assert record.state == OK and record.checked_at == NOW.isoformat(timespec="seconds")


def test_same_list_again_has_no_change(tmp_path):
    store = ModelStore(tmp_path / "models.json")
    store.succeed("a", ["glm-4.6"], "接口", NOW)
    record = store.succeed("a", ["glm-4.6"], "接口", LATER)
    assert (record.baseline, record.changed) == (False, False)


def test_added_and_removed_models_are_listed_separately(tmp_path):
    store = ModelStore(tmp_path / "models.json")
    store.succeed("a", ["glm-4.5", "glm-4.6"], "接口", NOW)
    record = store.succeed("a", ["glm-4.6", "glm-4.7"], "接口", LATER)
    assert (record.added, record.removed) == (["glm-4.7"], ["glm-4.5"])
    assert record.changed and not record.notified
    store.mark_notified("a")
    assert store.pending() == []


def test_failed_read_keeps_the_old_list_and_reports_nothing(tmp_path):
    store = ModelStore(tmp_path / "models.json")
    store.succeed("a", ["glm-4.6"], "接口", NOW)
    record = store.fail("a", FAILED, "这次没读到模型", LATER)
    assert (record.names, record.added, record.removed, record.state) == (["glm-4.6"], [], [], FAILED)
    assert record.checked_at == NOW.isoformat(timespec="seconds")  # 名单还是上次读到的那份


def test_read_after_a_failure_compares_with_the_last_good_list(tmp_path):
    store = ModelStore(tmp_path / "models.json")
    store.succeed("a", ["glm-4.6"], "接口", NOW)
    store.fail("a", FAILED, "这次没读到模型", NOW + timedelta(hours=1))
    record = store.succeed("a", ["glm-4.6", "glm-4.7"], "接口", LATER)
    assert (record.added, record.removed) == (["glm-4.7"], [])


def test_first_ever_read_that_fails_has_no_baseline(tmp_path):
    store = ModelStore(tmp_path / "models.json")
    record = store.fail("a", FAILED, "这次没读到模型", NOW)
    assert (record.names, record.baseline) == ([], False)
    assert store.succeed("a", ["glm-4.6"], "接口", LATER).baseline is True  # 第一次读到才算基线


def test_desk_without_models_is_recorded_as_not_provided(tmp_path):
    store = ModelStore(tmp_path / "models.json")
    record = store.fail("minimax", NOT_PROVIDED, "用量台没给模型", NOW)
    assert (record.state, record.message) == (NOT_PROVIDED, "用量台没给模型")


def test_records_survive_reopening(tmp_path):
    path = tmp_path / "models.json"
    ModelStore(path).succeed("a", ["glm-4.6"], "接口", NOW)
    assert ModelStore(path).get("a").names == ["glm-4.6"]


def test_unreadable_file_starts_over_as_an_empty_store(tmp_path):
    path = tmp_path / "models.json"
    path.write_text("{ 坏掉的文件", encoding="utf-8")
    assert ModelStore(path).keys() == []


def test_a_change_awaits_its_notification(tmp_path):
    store = ModelStore(tmp_path / "models.json")
    store.succeed("a", ["glm-4.6"], "接口", NOW)
    assert store.pending() == []
    store.succeed("a", ["glm-4.7"], "接口", LATER)
    assert store.pending() == ["a"]
    store.mark_notified("a")
    assert store.pending() == []
    saved = json.loads((tmp_path / "models.json").read_text(encoding="utf-8"))
    assert saved["providers"]["a"]["notified"] is True
    assert model_store.OK == OK


def test_a_change_that_was_not_notified_survives_the_next_unchanged_read(tmp_path):
    # 通知没发出去的变化，不能因为下一次读到的名单没变就算作「已经通知」
    store = ModelStore(tmp_path / "models.json")
    store.succeed("a", ["glm-4.6"], "接口", NOW)
    store.succeed("a", ["glm-4.6", "glm-5"], "接口", NOW + timedelta(days=1))
    assert store.pending() == ["a"]
    later = store.succeed("a", ["glm-4.6", "glm-5"], "接口", NOW + timedelta(days=2))
    assert later.added == ["glm-5"] and store.pending() == ["a"]
    store.mark_notified("a")
    assert store.pending() == []


def test_a_read_that_started_before_the_account_was_cleared_is_dropped(tmp_path):
    store = ModelStore(tmp_path / "models.json")
    store.succeed("a", ["glm-4.6"], "接口", NOW)
    started = store.cleared_count("a")   # 开始读取
    store.forget("a")                    # 读取期间账号被清除
    store.succeed("a", ["glm-4.6"], "接口", LATER, started)   # 读取结束，结果不该写回
    assert store.get("a").names == []
    store.succeed("a", ["glm-4.6"], "接口", LATER)   # 清除之后的正常读取才会记录
    assert store.get("a").names == ["glm-4.6"]


def test_reading_the_list_a_different_way_sets_a_new_baseline(tmp_path):
    # 接口和页面文字读到的范围可能不同：换了读法就重新建基线，不报一批假的「下架」
    store = ModelStore(tmp_path / "models.json")
    store.succeed("a", ["m-1", "m-2", "m-3", "m-4"], "接口", NOW)
    record = store.succeed("a", ["m-1", "m-2"], "页面文字", LATER)
    assert (record.baseline, record.added, record.removed) == (True, [], [])
    record = store.succeed("a", ["m-1", "m-2", "m-5"], "页面文字", LATER + timedelta(days=1))
    assert (record.added, record.removed) == (["m-5"], [])


def test_each_reading_method_is_compared_with_its_own_previous_list(tmp_path):
    # 接口读到 4 个；第二天接口没响应，改从页面文字读到 2 个；第三天接口恢复
    store = ModelStore(tmp_path / "models.json")
    store.succeed("a", ["m-1", "m-2", "m-3", "m-4"], "接口", NOW)
    from_text = store.succeed("a", ["m-1", "m-2"], "页面文字", NOW + timedelta(days=1))
    assert (from_text.baseline, from_text.removed) == (True, [])  # 不把读法的切换报成「下架 2 个」
    back = store.succeed("a", ["m-1", "m-2", "m-3", "m-4", "m-5"], "接口", NOW + timedelta(days=2))
    assert (back.baseline, back.added, back.removed) == (False, ["m-5"], [])  # 和上一次接口读到的比，真正的新增不会漏
    store.mark_notified("a")  # 这条新增已经通知过了
    again = store.succeed("a", ["m-1", "m-2"], "页面文字", NOW + timedelta(days=3))
    assert (again.added, again.removed) == ([], [])  # 页面文字这边名单没变，也不会重复提示


def test_an_unsent_notification_survives_a_switch_of_reading_method(tmp_path):
    store = ModelStore(tmp_path / "models.json")
    store.succeed("a", ["m-1"], "接口", NOW)
    store.succeed("a", ["m-1", "m-2"], "接口", NOW + timedelta(days=1))   # 有变化，但通知还没发出去
    switched = store.succeed("a", ["m-1", "m-2"], "页面文字", NOW + timedelta(hours=2))
    assert switched.added == ["m-2"] and store.pending() == ["a"]


def test_a_failed_read_that_started_before_the_account_was_cleared_is_dropped(tmp_path):
    store = ModelStore(tmp_path / "models.json")
    store.succeed("a", ["m-1"], "接口", NOW)
    started = store.cleared_count("a")
    store.forget("a")
    store.fail("a", "failed", "这次没读到模型", LATER, started)   # 读取期间账号被清除，之后读取失败
    assert store.get("a").state == ""  # 没有把记录建回来
    store.fail("a", "failed", "这次没读到模型", LATER)
    assert store.get("a").state == "failed"
