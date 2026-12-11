"""从接口返回或页面文字里找出模型名单。只认模型标识，不看价格和说明。"""

from __future__ import annotations

import re

from .web_words import WEEK_WORDS, has, rejected, tokens

MODEL_KEY_WORDS = ("model", "models")
# 列表里每一项用哪个字段当模型标识，按这个顺序找
ID_FIELDS = ("id", "model", "model_id", "modelid", "model_name", "modelname", "slug", "code", "name", "value", "key")
MAX_NAME_LENGTH = 80
MAX_MODELS = 1000

# 像「glm-4.6」「claude-sonnet-5-5」「gpt-5.2」这样的写法：字母开头，中间有 . - _ 连接的部分
_MODEL_TOKEN = re.compile(r"(?<![A-Za-z0-9_.-])([A-Za-z][A-Za-z0-9]*(?:[.\-_][A-Za-z0-9]+)+)(?![A-Za-z0-9_.-])")
_FILE_AND_SITE_ENDINGS = (".js", ".css", ".html", ".json", ".png", ".jpg", ".svg", ".ico", ".woff", ".md", ".txt",
                          ".xml", ".exe", ".dll", ".com", ".cn", ".net", ".org", ".io", ".co", ".ai")
_NOISE = {"utf-8", "utf-16", "zh-cn", "en-us", "zh-tw", "sha-256", "sha-512", "h-264", "h-265", "es-419"}
# 「build-7」「chrome-131」这类是版本或构建号，不是模型
_NOISE_PREFIX = re.compile(
    r"^(build|release|version|ver|rev|commit|sha|update|beta|alpha|rc|dev|test|chrome|chromium|firefox|safari|edge|"
    r"node|npm|python|java|windows|macos|ios|android|sdk|api|http|https|www|utf|iso|ecma|rfc|x86|x64|amd64|arm|"
    r"unity|webkit|gecko|sqlite|openssl|cuda|tls|ssl|hsts|cors)[-._]?\d"
)
_FAMILY = re.compile(r"^(gpt|claude|glm|chatglm|qwen|deepseek|kimi|moonshot|gemini|grok|minimax|doubao|ernie|step|"
                     r"internlm|llama|mistral|command|phi-|hunyuan|spark|nemotron|skywork)")


def _clean(value: object) -> str | None:
    """可以当模型标识的字符串：一行以内、不太长。"""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or len(text) > MAX_NAME_LENGTH or "\n" in text:
        return None
    return text


def _ids_from_list(items: list) -> list[str]:
    found: list[str] = []
    for item in items:
        if isinstance(item, str):
            name = _clean(item)
        elif isinstance(item, dict):
            name = next((found_name for field in ID_FIELDS
                         if (found_name := _clean(item.get(field))) is not None), None)
        else:
            name = None
        if name is not None:
            found.append(name)
    return found


def _allowed(words: list[str], weekly: bool) -> bool:
    return not weekly or has(words, WEEK_WORDS)  # 周额度只认带「周」的那一组


def _walk(node: object, path_words: list[str], weekly: bool, out: list[str]) -> None:
    if rejected(path_words):
        return  # 整条路径上有价目、账单这类词，里面的名单不要
    if isinstance(node, list):
        # OpenAI 风格：{"data": [{"id": "gpt-4o", "object": "model"}, ...]}
        if node and all(isinstance(i, dict) and i.get("object") == "model" for i in node) and _allowed(path_words, weekly):
            out.extend(_ids_from_list(node))
        for item in node:
            _walk(item, path_words, weekly, out)
        return
    if not isinstance(node, dict):
        return
    for key, value in node.items():
        words = tokens(key)
        scoped = path_words + words
        if rejected(scoped):
            continue
        if has(words, MODEL_KEY_WORDS) and _allowed(scoped, weekly):
            if isinstance(value, list):
                out.extend(_ids_from_list(value))
            elif (isinstance(value, dict) and value and all(isinstance(v, (dict, list)) for v in value.values())
                  and words[-1] in ("models", "list")):  # modelConfig 这类设置的子键不是模型名
                out.extend(name for name in map(_clean, value.keys()) if name is not None)  # 标识当键名用
        _walk(value, scoped, weekly, out)


def _dedupe(names: list[str]) -> list[str]:
    unique = list(dict.fromkeys(names))
    return unique if len(unique) <= MAX_MODELS else []  # 多得不合理，多半不是模型名单


def extract_models(payload: object, weekly: bool = False) -> list[str]:
    """从一份接口返回里找模型名单。找不到返回空列表。"""
    out: list[str] = []
    _walk(payload, [], weekly, out)
    return _dedupe(out)


def _looks_like_model(name: str) -> bool:
    lowered = name.lower()
    if lowered in _NOISE or lowered.endswith(_FILE_AND_SITE_ENDINGS) or _NOISE_PREFIX.match(lowered):
        return False
    if re.match(r"^v\d", lowered):
        return False  # 版本号
    return any(c.isdigit() for c in name) or bool(_FAMILY.match(lowered))


def extract_models_from_text(chunks: list[str], weekly: bool = False) -> list[str]:
    """从页面文字里找模型名单。

    周额度只看带「周」的文字块，不把页面上别的位置的模型名算进来。
    其它页面：页面上有提到「模型」的地方才找，找的时候看整页，因为模型名常是一行一个单独列出的。
    """
    if weekly:
        candidates = [chunk for chunk in chunks if has(tokens(chunk), WEEK_WORDS)]
    elif any("模型" in chunk or has(tokens(chunk), MODEL_KEY_WORDS) for chunk in chunks):
        candidates = chunks
    else:
        return []
    found = [match.group(1) for chunk in candidates if not rejected(tokens(chunk))
             for match in _MODEL_TOKEN.finditer(chunk) if _looks_like_model(match.group(1))]
    return _dedupe(found)


def model_diff(old: list[str], new: list[str]) -> tuple[list[str], list[str]]:
    """对比两份名单：返回（新增的，下架的）。"""
    old_set, new_set = set(old), set(new)
    return [name for name in new if name not in old_set], [name for name in old if name not in new_set]
