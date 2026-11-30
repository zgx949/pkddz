"""agents 层未定价网关的实际计数；保留 raw 分项，绝不推定费用。"""

from pkddz.agents.agent_cost import Usage
from pkddz.agents.sdk_json import finite_object
from pkddz.agents.sdk_usage_fields import count, optional_count
from pkddz.store import JsonObject


def gateway_usage(protocol: str, raw: JsonObject) -> Usage:
    """仅用于 Unpriced 原生响应，省略的官方可选计数为零。"""
    if protocol == "generateContent":
        return _gemini(finite_object(raw.get("usageMetadata")))
    usage = finite_object(raw.get("usage"))
    if protocol == "messages":
        cached = optional_count(usage, "cache_read_input_tokens")
        created = optional_count(usage, "cache_creation_input_tokens")
        return Usage(
            count(usage.get("input_tokens")) + cached + created,
            count(usage.get("output_tokens")),
            cached,
        )
    details: JsonObject = {}
    if usage.get("input_tokens_details") is not None:
        details = finite_object(usage["input_tokens_details"])
    result = Usage(
        count(usage.get("input_tokens")),
        count(usage.get("output_tokens")),
        optional_count(details, "cached_tokens"),
    )
    _total(usage, "total_tokens", result)
    return result


def _gemini(usage: JsonObject) -> Usage:
    result = Usage(
        count(usage.get("promptTokenCount")),
        optional_count(usage, "candidatesTokenCount")
        + optional_count(usage, "thoughtsTokenCount"),
        optional_count(usage, "cachedContentTokenCount"),
    )
    _total(usage, "totalTokenCount", result)
    return result


def _total(usage: JsonObject, key: str, result: Usage) -> None:
    if count(usage.get(key)) != result.input_tokens + result.output_tokens:
        raise ValueError("网关实际 token 总数不一致")
