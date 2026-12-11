"""用接口密钥向网站查询模型名单。密钥来自 CC Switch（见 ccswitch.py），只在内存里用。"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import requests

from .app_logging import get_logger
from .ccswitch import ApiSource

LOG = get_logger("api")
TIMEOUT = 25.0
MAX_MODELS = 2000


@dataclass
class ApiResult:
    status: str  # ok 读到了 / not_found 接口没有给出名单 / error 请求出错
    message: str = ""
    models: list[str] = field(default_factory=list)


class _Bearer(requests.auth.AuthBase):
    """把密钥放进请求头。密钥不拼在参数里，请求出错时异常信息里就不会带出密钥。"""

    def __init__(self, api_key: str) -> None:
        self._key = api_key

    def __call__(self, request: requests.PreparedRequest) -> requests.PreparedRequest:
        request.headers["Authorization"] = f"Bearer {self._key}"
        return request


def is_internal(host: str) -> bool:
    """是不是内网地址。内网直连，不走代理；外网走系统代理。"""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_private or address.is_loopback


def _ids(payload: object) -> list[str]:
    """接口返回里的模型标识：兼容「data 列表」和「直接给列表」两种写法。"""
    items = payload.get("data") if isinstance(payload, dict) else payload
    found: list[str] = []
    for item in items if isinstance(items, list) else []:
        name = item.get("id") if isinstance(item, dict) else item
        if isinstance(name, str) and name and len(name) <= 120 and "\n" not in name:
            found.append(name)
    return list(dict.fromkeys(found))


def fetch_models(base_url: str, api_key: str) -> ApiResult:
    """向 {接口地址}/v1/models 查询模型名单。返回的说明里不带密钥。"""
    session = requests.Session()
    session.trust_env = not is_internal(urlsplit(base_url).hostname or "")
    url = base_url.rstrip("/") + "/v1/models"
    try:
        response = session.get(url, timeout=TIMEOUT, headers={"Accept": "application/json"}, auth=_Bearer(api_key))
        if response.status_code in (401, 403, 404):  # 有的网站要换成 x-api-key 这种请求头
            response = session.get(url, timeout=TIMEOUT, headers={"Accept": "application/json", "x-api-key": api_key})
        if response.status_code != 200:
            return ApiResult("error", f"接口返回 HTTP {response.status_code}")
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        LOG.info("%s：查询模型名单没成功（%s）", urlsplit(base_url).netloc, exc.__class__.__name__)
        return ApiResult("error", f"请求没成功（{exc.__class__.__name__}）")
    finally:
        session.close()
    models = _ids(payload)
    if not models or len(models) > MAX_MODELS:
        return ApiResult("not_found", "接口没有给出模型名单")
    return ApiResult("ok", models=models)


def fetch_models_via(source: ApiSource) -> ApiResult:
    return fetch_models(source.base_url, source.api_key)
