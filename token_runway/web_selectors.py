"""按配置里写好的页面元素选择器读余额。

每个字段一个选择器（remaining / used / total / unit / expires_at / reset_at），
取元素文字里的第一个数字和它后面跟着的单位。
"""

from __future__ import annotations

import re
from datetime import datetime

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

from .timeutil import parse_datetime
from .web_dom import _NUMBER, _UNIT
from .web_extract import Reading
from .web_words import normalize_unit


def _text(page: Page, selector: str) -> str | None:
    """选择器对应的元素的文字；页面上没有这个元素返回 None。"""
    try:
        locator = page.locator(selector).first
        if locator.count() == 0:
            return None
        return locator.inner_text(timeout=3000)
    except PlaywrightError:
        return None


_AMOUNT_RE = re.compile(r"([$¥￥]?)\s*" + _NUMBER + r"\s*" + _UNIT + r"?")
_SYMBOL_UNITS = {"$": "美元", "¥": "元", "￥": "元"}


def _amount(page: Page, selector: str | None) -> tuple[float | None, str | None]:
    if not selector:
        return None, None
    matched = _AMOUNT_RE.search(_text(page, selector) or "")
    if matched is None:
        return None, None
    symbol, number, unit = matched.groups()
    return float(number.replace(",", "")), normalize_unit(unit) or _SYMBOL_UNITS.get(symbol)


def _moment(page: Page, selector: str | None) -> datetime | None:
    return parse_datetime(_text(page, selector)) if selector else None


def extract_by_selectors(page: Page, selectors: dict[str, str]) -> Reading | None:
    """按选择器读余额。没配 remaining，也没有 used + total，返回 None。"""
    remaining, unit = _amount(page, selectors.get("remaining"))
    used, _ = _amount(page, selectors.get("used"))
    total, _ = _amount(page, selectors.get("total"))
    if remaining is None and used is not None and total is not None:
        remaining = total - used
    if remaining is None:
        return None
    return Reading(
        remaining=remaining,
        used=used,
        total=total,
        unit=normalize_unit(_text(page, selectors["unit"])) if selectors.get("unit") else unit,
        expires_at=_moment(page, selectors.get("expires_at")),
        reset_at=_moment(page, selectors.get("reset_at")),
        score=5,
        path="页面元素",
    )
