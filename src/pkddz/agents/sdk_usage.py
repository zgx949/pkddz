"""agents 层按 raw 官方字段归一 usage；未表达价格维度明确费用不完整。"""

from pkddz.agents.agent_cost import Usage
from pkddz.agents.sdk_json import finite_object
from pkddz.agents.sdk_usage_fields import (
    category,
    count,
    detail_object,
    optional_count,
    text_breakdown,
    within_total,
    zero_fields,
    zero_object,
)
from pkddz.store import JsonObject


def openai_usage(raw: JsonObject) -> Usage | None:
    """推理/预测已在 completion 总数内；可选分项严格校验但不二加。"""
    usage = finite_object(raw.get("usage"))
    prompt = detail_object(
        usage.get("prompt_tokens_details"),
        (
            "audio_tokens",
            "cache_write_tokens",
            "cached_tokens",
            "image_tokens",
            "text_tokens",
        ),
    )
    output = detail_object(
        usage.get("completion_tokens_details"),
        (
            "accepted_prediction_tokens",
            "audio_tokens",
            "reasoning_tokens",
            "rejected_prediction_tokens",
            "text_tokens",
        ),
    )
    if not category(raw, "service_tier", ("default",)):
        return None
    if not zero_fields(
        prompt, ("audio_tokens", "image_tokens", "cache_write_tokens")
    ) or not zero_fields(output, ("audio_tokens",)):
        return None
    result = Usage(
        count(usage.get("prompt_tokens")),
        count(usage.get("completion_tokens")),
        count(prompt.get("cached_tokens")),
    )
    if (
        count(usage.get("total_tokens")) != result.input_tokens + result.output_tokens
        or not within_total(prompt, result.input_tokens)
        or not within_total(output, result.output_tokens)
    ):
        return None
    return result


def anthropic_usage(raw: JsonObject) -> Usage | None:
    """缓存读取加入输入；显式 speed/tier/工具/写缓存分项不能被默认为普通费用。"""
    usage = finite_object(raw.get("usage"))
    if not _anthropic_dimensions(usage):
        return None
    cached = count(usage.get("cache_read_input_tokens"))
    result = Usage(
        count(usage.get("input_tokens")) + cached,
        count(usage.get("output_tokens")),
        cached,
    )
    details = usage.get("output_tokens_details")
    if (
        details is not None
        and count(finite_object(details).get("thinking_tokens")) > result.output_tokens
    ):
        return None
    return result


def _anthropic_dimensions(usage: JsonObject) -> bool:
    if count(usage.get("cache_creation_input_tokens")) != 0:
        return False
    categories = (
        category(usage, "service_tier", ("standard",))
        and category(usage, "speed", ("standard",))
        and category(usage, "inference_geo", ("global",))
    )
    server = zero_object(
        usage, "server_tool_use", ("web_fetch_requests", "web_search_requests")
    )
    creation = zero_object(
        usage,
        "cache_creation",
        ("ephemeral_1h_input_tokens", "ephemeral_5m_input_tokens"),
    )
    return categories and server and creation


def gemini_usage(raw: JsonObject) -> Usage | None:
    """按 Developer 原始 serviceTier/四类模态分项检查，绝不依赖 SDK coerce。"""
    usage = finite_object(raw.get("usageMetadata"))
    if not category(
        usage, "serviceTier", ("standard", "unspecified"), nullable=False
    ) or not category(usage, "trafficType", ("ON_DEMAND",)):
        return None
    if optional_count(usage, "toolUsePromptTokenCount", nullable=False) != 0:
        return None
    prompt = count(usage.get("promptTokenCount"))
    candidates = count(usage.get("candidatesTokenCount"))
    thoughts = count(usage.get("thoughtsTokenCount"))
    result = Usage(
        prompt, candidates + thoughts, count(usage.get("cachedContentTokenCount"))
    )
    if count(
        usage.get("totalTokenCount")
    ) != prompt + candidates + thoughts or not _gemini_breakdowns(usage, result):
        return None
    return result


def _gemini_breakdowns(usage: JsonObject, result: Usage) -> bool:
    return (
        text_breakdown(usage, "promptTokensDetails", result.input_tokens)
        and text_breakdown(usage, "cacheTokensDetails", result.cached_input_tokens)
        and text_breakdown(
            usage, "candidatesTokensDetails", count(usage.get("candidatesTokenCount"))
        )
        and text_breakdown(usage, "toolUsePromptTokensDetails", 0)
    )
