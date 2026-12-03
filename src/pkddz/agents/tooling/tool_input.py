"""T17 工具安全入参副本与已知参数失败；不保留原 Pydantic 异常图。"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from pydantic import JsonValue, TypeAdapter, ValidationError

from pkddz.agents.audit.agent_messages import object_copy, safe_json
from pkddz.agents.tooling.tool_models import SubmitActionArgs, ToolDefinition, ToolModel
from pkddz.store import JsonObject

_JSON = TypeAdapter(JsonValue)
type ContentFilter = Callable[[str], str]
INPUT_FAILURE_MESSAGE = "工具参数不符合定义，请检查字段、类型和取值后重试"


class ToolInputError(ValueError):
    """公共安全参数错误，不添加规则原因码或保存原始参数/异常。"""


class KnownInputFailureError(ToolInputError):
    """仅在安全失败事实已经持久化后产生，允许按玩家失败结算和纠正。"""

    def __init__(self) -> None:
        """固定摘要，无原输入、ValidationError、cause 或 context。"""
        super().__init__(INPUT_FAILURE_MESSAGE)


@dataclass(frozen=True)
class ToolArguments:
    """验证仅用原对象副本；失败记录仅用 safe，二者不共享可变容器。"""

    raw: JsonObject | None
    safe: JsonObject


def arguments(args: Mapping[str, object], secrets: tuple[str, ...]) -> ToolArguments:
    """生成安全日志副本；非 JSON 输入只保留固定摘要，不调用其 repr。"""
    raw = _json_object(args)
    if raw is None:
        return ToolArguments(
            None, object_copy(safe_json(_identity_fields(args), secrets))
        )
    return ToolArguments(raw, object_copy(safe_json(raw, secrets)))


def _json_object(args: Mapping[str, object]) -> JsonObject | None:
    try:
        return object_copy(_JSON.validate_python(dict(args)))
    except ValidationError:
        return None


def _identity_fields(args: Mapping[str, object]) -> JsonObject:
    result: JsonObject = {}
    for key in ("turn_id", "request_id"):
        value = args.get(key)
        if isinstance(value, (str, int)):
            result[key] = value
    return result


def filtered(value: str | None, content_filter: ContentFilter) -> str | None:
    """仅对存在的演出文本应用可信过滤器。"""
    if value is None:
        return None
    return content_filter(value)


def identity(
    args: Mapping[str, object], secrets: tuple[str, ...]
) -> SubmitActionArgs | None:
    """只验证安全 request_id/turn_id，完整 schema 错误须在准入计费后处理。"""
    request_id = args.get("request_id")
    if isinstance(request_id, str) and safe_json(request_id, secrets) != request_id:
        raise ToolInputError("结构性请求标识包含敏感信息，拒绝执行")
    try:
        return SubmitActionArgs.model_validate(
            {
                "turn_id": args.get("turn_id"),
                "request_id": request_id,
                "cards": "",
            }
        )
    except ValidationError:
        return None


def parameters(definition: ToolDefinition, data: ToolArguments) -> ToolModel | None:
    """已知入参失败返回 None；离开 except 后由调用者抛固定安全异常。"""
    if data.raw is None or data.raw != data.safe:
        return None
    try:
        return definition.parameters.model_validate(data.raw)
    except ValidationError:
        return None
