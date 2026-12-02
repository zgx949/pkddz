"""agents 层 SDK 输出的有限 JSON、严格工具参数及安全错误分类。"""

import json
from collections.abc import Iterable

from pydantic import JsonValue, TypeAdapter

from pkddz.agents.agent_messages import object_copy, safe_json
from pkddz.agents.agent_types import ProviderFailure, RetryableProviderError
from pkddz.store import JsonObject

_RATE_LIMIT = 429
_SERVER_MIN = 500
_SERVER_MAX = 599
_OVERLOADED = 529


class SDKError(RuntimeError):
    """不可退款的 SDK/认证/配置/响应错误；不保存 SDK 异常或凭证。"""


def dumps(value: JsonValue) -> str:
    """稳定编码并拒绝非有限值。"""
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True)


def _pairs(items: Iterable[tuple[str, JsonValue]]) -> JsonObject:
    result: JsonObject = {}
    for key, value in items:
        if key in result:
            raise ValueError("JSON 对象有重复键")
        result[key] = value
    return result


def _constant(_value: str) -> None:
    raise ValueError("JSON 不允许非有限数")


def finite_object(value: object) -> JsonObject:
    """拒绝非对象、NaN/Inf、非字符串键和不可序列化 SDK 内容。"""
    checked = TypeAdapter(dict[str, JsonValue]).validate_python(value, strict=True)
    dumps(checked)
    return checked


def arguments(value: object) -> JsonObject:
    """严格解析完整 JSON 对象，不把坏输入兜底为空对象。"""
    if isinstance(value, str):
        value = json.loads(value, object_pairs_hook=_pairs, parse_constant=_constant)
    return finite_object(value)


def required_text(value: object) -> str:
    """拒绝空或不完整的 ID、名称和文本字段。"""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("需要非空文本字段")
    return value


def objects(value: object) -> list[JsonObject]:
    """要求对象数组，不丢弃坏项。"""
    if not isinstance(value, list):
        raise ValueError("需要对象数组")
    return [finite_object(item) for item in value]


def sanitized(value: JsonObject, key: str) -> JsonObject:
    """复制官方 JSON 输出并遮蔽显式凭证，保留全部可审计字段。"""
    return object_copy(safe_json(finite_object(value), (key,)))


def status_error(
    status: int, *, anthropic: bool = False
) -> SDKError | RetryableProviderError:
    """只将确认的429/5xx/Anthropic529映射为平台失败。"""
    kind: ProviderFailure | None = None
    if status == _RATE_LIMIT:
        kind = ProviderFailure.RATE_LIMIT
    elif anthropic and status == _OVERLOADED:
        kind = ProviderFailure.OVERLOADED
    elif _SERVER_MIN <= status <= _SERVER_MAX:
        kind = ProviderFailure.SERVER
    if kind is not None:
        return RetryableProviderError(kind, f"供应商返回 HTTP {status}（瞬态平台故障）")
    return SDKError(f"供应商返回 HTTP {status}（可能触发内容审核、授权或参数拒绝）")
