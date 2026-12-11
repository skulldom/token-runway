"""从页面上看得见的文字里找余额。

只认「标签和数字写在一起」的情况，比如「余额 12.5」「已用 3 / 总量 10」。
一页上找出几个互相矛盾的数时不算数，返回 None，由卡片写明没找到。
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from .timeutil import now_local, parse_datetime, parse_duration_seconds
from .web_extract import Reading
from .web_words import WEEK_WORDS, has, normalize_unit, rejected, tokens

# 收集页面上的短文字块：只留最里层、长度不超过 80 的元素文字。innerText 不含隐藏元素。
CHUNK_JS = """() => {
  const out = new Set();
  const clean = el => (el.innerText || '').replace(/\\s+/g, ' ').trim();
  for (const el of document.querySelectorAll('body *')) {
    const text = clean(el);
    if (!text || text.length > 80) continue;
    let wrapper = false;
    for (const child of el.children) {
      const childText = clean(child);
      if (childText && childText.length >= text.length) { wrapper = true; break; }
    }
    if (!wrapper) out.add(text);
  }
  // 标签单独占一块、数字在紧挨着的下一块（比如「剩余额度」后面跟着「$10.18」）：把两块拼成一行
  const LABEL = /^(账户余额|可用余额|剩余额度|剩余余额|当前余额|余额|剩余|可用额度|可用|积分|已使用|已用|使用量|总额|总量|到期时间|到期日)$/;
  const clean2 = el => (el.innerText || '').replace(/\\s+/g, ' ').trim();
  for (const el of document.querySelectorAll('body *')) {
    const text = clean2(el);
    if (el.children.length || !LABEL.test(text)) continue;
    let box = el;
    while (box.parentElement && clean2(box.parentElement).startsWith(text) && clean2(box.parentElement).length <= 16) box = box.parentElement;
    for (let next = box.nextElementSibling, step = 0; next && step < 3; next = next.nextElementSibling, step++) {
      const value = clean2(next);
      if (value && value.length <= 40) { out.add(text + ' ' + value); if (/^[$¥￥]?\\s*[\\d,]/.test(value)) break; }
    }
  }
  return Array.from(out);
}"""

_NUMBER = r"(-?[\d,]+(?:\.\d+)?)"
_UNIT = r"(百万\s*[Tt]okens|[Mm]illion\s*[Tt]okens|美元|元|积分|点|[Tt]okens?)"
_DATE = r"\d{4}\s*[-/.年]\s*\d{1,2}\s*[-/.月]\s*\d{1,2}\s*日?(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?"
# 标签 + 可选货币符号 + 数字 + 可选单位
# 标签后面是金额。两种写法：标签后面直接是数字（可以带货币符号）；
# 或者中间隔着几个字（比如状态「正常」），这时数字必须带货币符号，免得把「余额不足 5 个」里的 5 当成余额。
_LABELLED = (r"(?P<label>%s)\s*[:：]?\s*(?:"
             r"(?P<symbol>[$¥￥]?)\s*(?P<number>" + _NUMBER + r")\s*(?P<unit>" + _UNIT + r")?"
             r"|[^$¥￥\d]{1,12}?\s*(?P<symbol2>[$¥￥])\s*(?P<number2>" + _NUMBER + r")\s*(?P<unit2>" + _UNIT + r")?)")
REMAIN_RE = re.compile(_LABELLED % r"余额|剩余|可用|积分|额度|remaining|balance|available|credits?|points?", re.IGNORECASE)
USED_RE = re.compile(_LABELLED % r"已用|已使用|使用量|used", re.IGNORECASE)
TOTAL_RE = re.compile(_LABELLED % r"总量|总额|上限|配额|total|limit", re.IGNORECASE)
# 「已使用 $84.97 / $200.00」：斜杠后面的是总额
_SLASH_TOTAL = re.compile(_NUMBER + r"\s*(?:/|of|共)\s*[$¥￥]?\s*" + _NUMBER, re.IGNORECASE)
EXPIRE_RE = re.compile(r"(到期时间|到期日期|到期|有效期至|有效期|expires?(?:\s+at|\s+on)?|expiry|expiration)\s*[:：]?\s*(" + _DATE + r")", re.IGNORECASE)
RESET_RE = re.compile(r"(下次重置|重置时间|下次刷新|next\s+reset|resets?(?:\s+at|\s+in)?)\s*[:：]?\s*(.{1,40})", re.IGNORECASE)
_DATE_LIKE = re.compile(_DATE)
_LABEL_UNITS = {"积分": "积分", "points": "积分", "point": "积分"}
_SYMBOL_UNITS = {"$": "美元", "¥": "元", "￥": "元"}


def _without_dates(text: str) -> str:
    """去掉日期再判断关键词，免得「12月31日」里的「月」被当成按月账单。"""
    return _DATE_LIKE.sub(" ", text)


def _find(pattern: re.Pattern[str], chunks: list[str]) -> list[tuple[float, str | None]]:
    found: list[tuple[float, str | None]] = []
    for chunk in chunks:
        matched = pattern.search(chunk)
        if matched is None:
            continue
        label, symbol, number, unit, symbol2, number2, unit2 = (
            matched.group("label"), matched.group("symbol"), matched.group("number"), matched.group("unit"),
            matched.group("symbol2"), matched.group("number2"), matched.group("unit2"),
        )
        if number is None:  # 标签和数字之间隔着别的字：这时一定带货币符号
            symbol, number, unit = symbol2, number2, unit2
        before = chunk[max(0, matched.start("label") - 2):matched.start("label")]
        found.append((
            float(number.replace(",", "")),
            normalize_unit(unit) or _SYMBOL_UNITS.get(symbol) or _LABEL_UNITS.get(label.lower())
            or ("积分" if before == "积分" else None),  # 「积分余额」：标签是余额，单位在前面
        ))
    return found


def _unique(found: list[tuple[float, str | None]]) -> tuple[float, str | None] | None:
    """只有一个数，或几个数完全一样，才算数。"""
    if not found or len({round(number, 9) for number, _unit in found}) > 1:
        return None
    return found[0]


def _moment(text: str, now: datetime) -> datetime | None:
    """一段文字里的时间：日期直接解析，「3 天 4 小时」这类倒计时按现在往后算。"""
    moment = parse_datetime(text)
    if moment is not None:
        return moment
    seconds = parse_duration_seconds(text)
    return now + timedelta(seconds=seconds) if seconds is not None else None


def _unique_time(values: list[datetime | None]) -> datetime | None:
    """只有一个时间，或几个完全一样，才算数。"""
    found = set(moment for moment in values if moment is not None)
    return found.pop() if len(found) == 1 else None


def _times(pattern: re.Pattern[str], chunks: list[str], now: datetime) -> list[datetime | None]:
    return [_moment(m.group(2), now) for chunk in chunks if (m := pattern.search(chunk))]


def extract_from_text(chunks: list[str], weekly: bool = False, now: datetime | None = None) -> Reading | None:
    """从页面文字块里找余额。找不到或拿不准返回 None。"""
    now = now or now_local()
    plain = [c for c in chunks if not rejected(tokens(_without_dates(c)))]
    kept = [c for c in plain if has(tokens(_without_dates(c)), WEEK_WORDS)] if weekly else plain
    remain = _unique(_find(REMAIN_RE, kept))
    used = _unique(_find(USED_RE, kept))
    total = _unique(_find(TOTAL_RE, kept))
    if total is None and used is not None:  # 「已使用 $84.97 / $200.00」：跟着已用的那个数是总额
        after_slash = _unique([(float(m.group(2).replace(",", "")), None) for c in kept if (m := _SLASH_TOTAL.search(c))])
        if after_slash is not None:
            total = (after_slash[0], used[1])
    if remain is None and used and total and total[0] >= used[0]:
        remain = (total[0] - used[0], used[1] or total[1])
    if remain is None:
        return None
    # 重置时间优先取带「周」的文字块；没有再看整页，页面上只有一个重置时间才用。
    reset_at = _unique_time(_times(RESET_RE, kept, now))
    if reset_at is None and weekly:
        reset_at = _unique_time(_times(RESET_RE, plain, now))
    return Reading(
        remaining=remain[0], used=used[0] if used else None, total=total[0] if total else None,
        unit=remain[1], expires_at=_unique_time(_times(EXPIRE_RE, plain, now)), reset_at=reset_at,
        score=1, path="页面文字",
    )
