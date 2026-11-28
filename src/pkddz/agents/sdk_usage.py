"""agents 层官方 usage 归一；无法用三栏 TokenPrice 表达时明确未知。"""

from pkddz.agents.agent_cost import Usage
from pkddz.agents.sdk_json import finite_object
from pkddz.store import JsonObject


def count(value: object) -> int:
    """实际计费计数必须显式为非负整数，缺失不等于零。"""
    if type(value) is not int or value < 0:
        raise ValueError("缺少有效 token 计数")
    return value


def openai_usage(raw: JsonObject) -> Usage | None:
    """推理/预测 token 已包含 completion_tokens，不重复相加。"""
    usage = finite_object(raw.get("usage"))
    prompt = finite_object(usage.get("prompt_tokens_details"))
    output = usage.get("completion_tokens_details")
    if _has_charge(
        prompt, ("audio_tokens", "image_tokens", "cache_write_tokens")
    ) or raw.get("service_tier") not in (None, "default"):
        return None
    if isinstance(output, dict) and _has_charge(output, ("audio_tokens",)):
        return None
    result = Usage(
        count(usage.get("prompt_tokens")),
        count(usage.get("completion_tokens")),
        count(prompt.get("cached_tokens")),
    )
    if count(usage.get("total_tokens")) != result.input_tokens + result.output_tokens:
        return None
    return result


def anthropic_usage(raw: JsonObject) -> Usage | None:
    """input_tokens 不含缓存读取/写入；缓存写入价格当前接口无法表达。"""
    usage = finite_object(raw.get("usage"))
    if count(usage.get("cache_creation_input_tokens")) != 0:
        return None
    if usage.get("service_tier") not in (None, "standard"):
        return None
    if usage.get("server_tool_use") or usage.get("speed") == "fast":
        return None
    cached = count(usage.get("cache_read_input_tokens"))
    return Usage(
        count(usage.get("input_tokens")) + cached,
        count(usage.get("output_tokens")),
        cached,
    )


def gemini_usage(raw: JsonObject) -> Usage | None:
    """prompt 包含 cached；候选与 thoughts 相加，每项仅计费一次。"""
    usage = finite_object(raw.get("usageMetadata"))
    if usage.get("trafficType") not in (None, "ON_DEMAND"):
        return None
    if usage.get("toolUsePromptTokenCount", 0) != 0:
        return None
    prompt = count(usage.get("promptTokenCount"))
    output = count(usage.get("candidatesTokenCount")) + count(
        usage.get("thoughtsTokenCount")
    )
    if count(usage.get("totalTokenCount")) != prompt + output:
        return None
    return Usage(prompt, output, count(usage.get("cachedContentTokenCount")))


def _has_charge(value: JsonObject, fields: tuple[str, ...]) -> bool:
    return any(value.get(field, 0) not in (None, 0) for field in fields)
