"""网页接口字段名的分词和归类。

各家接口的键名写法不一（remaining_balance、remainingBalance、剩余额度……），
这里统一拆成小写词，再看里面有没有「余额」「已用」「周」这类词。
"""

from __future__ import annotations

import re

# 剩余：直接是余额/剩余/可用
REMAIN_WORDS = ("balance", "remain", "remaining", "available", "left", "credit", "wallet", "points", "point",
                "余额", "剩余", "可用", "积分", "额度", "balancevalue", "leftvalue", "remainvalue")
# 已用
USED_WORDS = ("used", "usage", "consumed", "consumption", "spent", "已用", "使用")
# 明确写着「当前 / 剩余 / 可用」的余额字段，比只写 balance 的更可信
SPECIFIC_REMAIN_WORDS = ("current", "remaining", "remain", "available", "left", "当前", "剩余", "可用")
# 总量
TOTAL_WORDS = ("total", "limit", "cap", "quota", "max", "总量", "总额", "上限", "配额",
              "balanceinit", "init", "initial")
# 到期
EXPIRE_WORDS = ("expire", "expires", "expiry", "expiration", "endtime", "validuntil", "due",
                "到期", "有效期", "结束时间")
# 重置
RESET_WORDS = ("reset", "resets", "refresh", "renew", "重置", "刷新")
# 重置倒计时的键里常见的单位词
COUNTDOWN_WORDS = ("in", "second", "seconds", "sec", "after", "秒", "倒计时")
# 周
WEEK_WORDS = ("week", "weekly", "周")
# 不要的：预充值、账单、每分钟限速、单价。每月额度本身要显示，所以「月」不在里面
REJECT_WORDS = ("prepaid", "minute", "rpm", "tpm", "bill", "invoice", "statement",
                "pric", "cost", "预充值", "每分钟", "限速", "账单", "单价", "价格")
RATE_LIMIT_WORDS = ("limit", "limits")
# 键名里直接带单位的
UNIT_HINTS = {
    "usd": "美元", "dollar": "美元", "dollars": "美元", "美元": "美元",
    "cny": "元", "rmb": "元", "元": "元",
    "points": "积分", "point": "积分", "积分": "积分",
    "tokens": "Tokens", "token": "Tokens",
}
UNIT_KEYS = ("unit", "currency", "unitname", "unitlabel", "单位")

_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_SPLIT = re.compile(r"[^0-9a-z一-鿿]+")
_NUMBER_TEXT = re.compile(r"-?\d+(\.\d+)?")


def tokens(key: object) -> list[str]:
    """把键名拆成小写词：remainingBalance → ['remaining', 'balance']；剩余额度 → ['剩余额度']。"""
    text = _CAMEL.sub("_", str(key)).lower()
    return [part for part in _SPLIT.split(text) if part]


def has(tokens_list: list[str], words: tuple[str, ...]) -> bool:
    """词表里有没有哪个词出现在这些词里。英文按整词（长词允许包含），中文按包含。"""
    for token in tokens_list:
        for word in words:
            if word.isascii():
                if word == token or (len(word) >= 4 and word in token):
                    return True
            elif word in token:
                return True
    return False


def rejected(tokens_list: list[str]) -> bool:
    """这组词是不是不要的内容。rate 和 limit 同时出现才算限速（rateLimit），单是 rate 不算。"""
    if has(tokens_list, REJECT_WORDS):
        return True
    return bool({"rate", "rates"} & set(tokens_list)) and has(tokens_list, RATE_LIMIT_WORDS)


def as_amount(value: object) -> float | None:
    """数字或纯数字字符串（可带千分位逗号）转成 float；太大或不是数字返回 None。"""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    if isinstance(value, str):
        text = value.strip().replace(",", "")
        if not _NUMBER_TEXT.fullmatch(text):
            return None
        value = float(text)
    number = float(value)
    return number if abs(number) < 1e9 else None  # 上十亿的更像是时间戳或编号


def normalize_unit(text: object) -> str | None:
    """单位写法归一：usd → 美元，million_tokens → 百万 Tokens；认不出的原样返回。"""
    if not isinstance(text, str) or not text.strip():
        return None
    raw = text.strip()
    lowered = raw.lower()
    if "百万" in lowered or "million" in lowered:
        return "百万 Tokens" if "token" in lowered else raw
    if "token" in lowered:
        return "Tokens"
    if lowered in {"usd", "dollar", "dollars", "美元", "$"}:
        return "美元"
    if lowered in {"cny", "rmb", "元", "¥", "￥"}:
        return "元"
    if lowered in {"points", "point", "积分"}:
        return "积分"
    return raw


def unit_from_tokens(tokens_list: list[str]) -> str | None:
    """键名里带的单位：balance_usd → 美元，remaining_points → 积分。"""
    for token in tokens_list:
        if token in UNIT_HINTS:
            return UNIT_HINTS[token]
    return None
