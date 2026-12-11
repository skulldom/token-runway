"""按候选字段名从接口返回里取值。

用量台和各家网页接口的字段名不统一，这里做一层兼容：给一串候选名字，取第一个存在的。
"""

from __future__ import annotations

from typing import Any


def first_value(data: dict[str, Any], keys: tuple[str, ...]) -> object | None:
    """按 keys 的顺序，返回第一个存在且非空的键的值。"""
    for key in keys:
        if key in data and data[key] is not None:
            return data[key]
    return None


def has_any(data: dict[str, Any], keys: tuple[str, ...]) -> bool:
    return any(key in data for key in keys)


def as_number(value: object) -> float | None:
    """数字或数字字符串转成 float；带千分位逗号的也能认；转不了返回 None。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip().replace(",", ""))
        except ValueError:
            return None
    return None


def as_text(value: object) -> str | None:
    """非空字符串原样返回（去掉首尾空白）；别的类型返回 None。"""
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def as_ratio(value: object) -> float | None:
    """剩余比例归一成 0~1。接口给 0~1 的小数或 0~100 的百分数都认。"""
    number = as_number(value)
    if number is None or number < 0:
        return None
    if number <= 1:
        return number
    if number <= 100:
        return number / 100.0
    return None
