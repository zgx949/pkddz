"""agents 层原生网关请求复用 SDK 两段发送门；无环境凭据或隐式重试。"""

import httpx2

from pkddz.agents.agent_cost import Unpriced
from pkddz.agents.gateway_io import GatewayResponseLimitError, public_boundary
from pkddz.agents.gateway_stream import GatewayTransport
from pkddz.agents.gateway_tools import gateway_tools
from pkddz.agents.provider_target import provider_origin
from pkddz.agents.sdk_capture import UnsafeSDKResponseError
from pkddz.agents.sdk_config import SDKConfig
from pkddz.agents.sdk_http import SDKHTTP
from pkddz.agents.sdk_json import SDKError, finite_object, status_error
from pkddz.agents.sdk_request_guard import SDKTarget
from pkddz.agents.sdk_session import SDKSession
from pkddz.store import JsonObject

_PATHS = {"responses": "/v1/responses", "messages": "/v1/messages"}
_READ_TIMEOUT_S = 60.0
_IO_TIMEOUT_S = 10.0


def gateway_session(config: SDKConfig, protocol: str) -> SDKSession:
    """凭据与协议绑定先于HTTP构造；其它价格/profile不能借用此入口。"""
    if (
        config.gateway is None
        or config.gateway.protocol != protocol
        or not isinstance(config.price, Unpriced)
    ):
        raise ValueError("需要匹配协议的显式未定价网关配置")
    return SDKSession(config, gateway_tools(config))


def protect(session: SDKSession, http: SDKHTTP, owner: object) -> None:
    """只允许批准origin与该协议精确path；不向官方host发送网关key。"""
    profile = session.config.gateway
    if profile is None:
        raise ValueError("缺少显式网关配置")
    path = _PATHS.get(profile.protocol)
    headers: tuple[tuple[str, str], ...] = (("authorization", f"Bearer {session.key}"),)
    if profile.protocol == "messages":
        headers = (("x-api-key", session.key), ("anthropic-version", "2023-06-01"))
    if profile.protocol == "generateContent":
        model = session.config.identity.model_id.removeprefix("models/")
        path = f"/v1beta/models/{model}:generateContent"
        headers = (("x-goog-api-key", session.key),)
    if path is None:
        raise ValueError("不支持的网关协议")
    http.capture.claim(owner)
    http.transport.inner = GatewayTransport(http.transport.inner)
    headers = (*headers, ("accept-encoding", "identity"))
    origin = provider_origin(profile.base_url)
    host = httpx2.URL(origin).netloc.decode()
    http.protect(SDKTarget(host, path, headers, origin), session.key)


async def request(http: SDKHTTP, body: JsonObject) -> JsonObject:
    """每次complete唯一HTTP；SDK ambient fallback会读取其它key，故用原生HTTP。"""
    target = http.guard.target
    if target is None:
        raise SDKError("网关目标未绑定")
    try:
        status, raw = await public_boundary(_read(http, body, target), http)
    except (UnsafeSDKResponseError, GatewayResponseLimitError):
        await http.guard.cancellation.checkpoint()
        return http.capture.invalid()
    await http.guard.cancellation.checkpoint()
    if status != httpx2.codes.OK:
        raise status_error(status, anthropic=target.path == "/v1/messages")
    return raw


async def _read(
    http: SDKHTTP, body: JsonObject, target: SDKTarget
) -> tuple[int, JsonObject]:
    response = await http.client.post(
        target.url(),
        json=body,
        timeout=httpx2.Timeout(
            _READ_TIMEOUT_S,
            connect=_IO_TIMEOUT_S,
            write=_IO_TIMEOUT_S,
            pool=_IO_TIMEOUT_S,
        ),
    )
    return response.status_code, _output(http, response, target.path)


def _output(http: SDKHTTP, response: httpx2.Response, path: str) -> JsonObject:
    try:
        raw = http.capture.output(finite_object(response.json()))
    except (ValueError, TypeError):
        return http.capture.invalid()
    raw["_gateway"] = {"transport": "native_http", "protocol_path": path}
    return raw
