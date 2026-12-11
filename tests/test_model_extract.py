"""模型名单提取的测试：各种写法的接口返回和页面文字。"""

from __future__ import annotations

from token_runway.model_extract import extract_models, extract_models_from_text, model_diff

OPENAI_STYLE = {"object": "list", "data": [{"id": "claude-sonnet-5-5", "object": "model", "owned_by": "b"},
                                            {"id": "gpt-5.2", "object": "model", "owned_by": "b"}]}
NESTED = {"code": 0, "data": {"models": [{"model_id": "glm-4.6", "display_name": "GLM-4.6"},
                                         {"model_id": "glm-4.5-air", "display_name": "GLM-4.5 Air"}]}}


def test_openai_style_list():
    assert extract_models(OPENAI_STYLE) == ["claude-sonnet-5-5", "gpt-5.2"]


def test_nested_models_key():
    assert extract_models(NESTED) == ["glm-4.6", "glm-4.5-air"]


def test_models_as_dict_keys():
    assert extract_models({"data": {"available_models": {"kimi-k2": {"status": "ok"}, "kimi-k2-thinking": {}}}}) == [
        "kimi-k2", "kimi-k2-thinking",
    ]


def test_string_list_under_models_key():
    assert extract_models({"models": ["minimax-m2", "minimax-m2.5"]}) == ["minimax-m2", "minimax-m2.5"]


def test_duplicates_are_removed_but_order_is_kept():
    assert extract_models({"models": ["a-1", "b-2", "a-1"]}) == ["a-1", "b-2"]


def test_weekly_only_takes_the_weekly_group():
    payload = {"weekly": {"models": ["grok-4-1-fast"]}, "api": {"models": ["grok-3", "grok-4"]}}
    assert extract_models(payload, weekly=True) == ["grok-4-1-fast"]


def test_billing_or_price_objects_are_not_models():
    assert extract_models({"pricing": {"models": [{"id": "x-1", "usd": 2}]}, "billing": {"models": ["y-2"]}}) == []


def test_absurdly_long_list_is_rejected():
    assert extract_models({"models": [f"m-{i}" for i in range(1500)]}) == []


def test_text_lists_each_name_on_its_own_line():
    chunks = ["可用模型", "claude-sonnet-5-5", "gpt-5.2", "claude-opus-4-2", "设置", "v1.2.3"]
    assert extract_models_from_text(chunks) == ["claude-sonnet-5-5", "gpt-5.2", "claude-opus-4-2"]


def test_text_without_any_mention_of_models_finds_nothing():
    assert extract_models_from_text(["余额 12.5", "claude-sonnet-5-5"]) == []


def test_weekly_text_only_reads_the_weekly_block():
    chunks = ["本周用量 grok-4-1-fast", "按月计费 grok-3 grok-4"]
    assert extract_models_from_text(chunks, weekly=True) == ["grok-4-1-fast"]


def test_versions_file_names_and_build_numbers_are_not_models():
    chunks = ["模型 glm-4.6 app.js index-2.html zh-CN utf-8 build-7 chrome-131 v2.0"]
    assert extract_models_from_text(chunks) == ["glm-4.6"]


def test_family_name_without_digits_is_still_a_model():
    assert extract_models_from_text(["模型列表 gpt-5 glm-4.6"]) == ["gpt-5", "glm-4.6"]


def test_diff_finds_added_and_removed():
    added, removed = model_diff(["a-1", "b-2"], ["b-2", "c-3"])
    assert (added, removed) == (["c-3"], ["a-1"])
    assert model_diff([], []) == ([], [])


def test_first_baseline_is_not_a_change():
    added, removed = model_diff([], ["a-1", "b-2"])
    assert (added, removed) == (["a-1", "b-2"], [])  # 第一次由调用方单独处理，不当成新增


def test_settings_object_is_not_mistaken_for_a_model_list():
    assert extract_models({"modelConfig": {"temperature": {}, "topP": {}}}) == []


def test_list_of_up_to_1000_models_is_accepted():
    assert len(extract_models({"models": [f"m-{i}" for i in range(800)]})) == 800
