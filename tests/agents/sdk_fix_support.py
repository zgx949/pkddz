"""T21 F1/F4 raw 计费邻界：原计数保持不变，仅变更被审查的辅助字段。"""

from copy import deepcopy

from sdk_fixtures import invocation, reply


def billing_cases(provider):
    if provider == "gemini":
        return _gemini_cases()
    if provider == "openai":
        return _openai_cases()
    return _anthropic_cases()


def _openai_cases():
    invalid = [False, "0", -1]
    result = [("prompt-audio", value, False) for value in invalid]
    result += [("output-audio", value, False) for value in invalid]
    result += [("prompt-audio", value, True) for value in (0,)]
    result.append(("prompt-audio", None, False))
    result += [("reasoning", value, False) for value in invalid]
    return [
        *result,
        ("reasoning", 5, True),
        ("tier", False, False),
        ("tier", "unknown", False),
        ("tier", None, True),
        ("tier", "default", True),
    ]


def _anthropic_cases():
    result = [("speed", value, False) for value in (False, "unknown", "fast", 0)]
    result += [("speed", value, True) for value in (None, "standard")]
    result += [("server", value, False) for value in (False, "0", -1, None)]
    result += [("thinking", value, False) for value in (False, "0", -1, None)]
    return [*result, ("server", 0, True), ("thinking", 5, True)]


def _gemini_cases():
    result = [
        ("tier", value, False) for value in ("priority", "flex", "unknown", False, None)
    ]
    result += [("tier", value, True) for value in ("standard", "unspecified")]
    result += [("tool-count", value, False) for value in (False, "0", -1, None)]
    result.append(("tool-count", 0, True))
    result += [
        ("modal-type", value, False)
        for value in ("AUDIO", "IMAGE", "VIDEO", "unknown", False, None)
    ]
    result += [("modal-count", value, False) for value in (False, "100", -1, None)]
    result += [("modal-list", value, False) for value in (False, {}, None)]
    result += [
        ("cache-audio", "AUDIO", False),
        ("candidate-audio", "AUDIO", False),
        ("tool-audio", "AUDIO", False),
    ]
    return [
        *result,
        ("modal-type", "TEXT", True),
        ("modal-list", [], True),
        ("all-text", None, True),
    ]


def billing_document(provider, case):
    field, value, _known = case
    document = reply(
        provider,
        [
            invocation(
                "submit", "submit_action", {"cards": "3", "request_id": "fee-fix"}
            )
        ],
        text="raw billing",
    )
    if provider == "openai":
        _openai_field(document, field, value)
    elif provider == "anthropic":
        _anthropic_field(document, field, value)
    else:
        _gemini_field(document, field, value)
    return document


def _openai_field(document, field, value):
    usage = document["usage"]
    if field == "tier":
        document["service_tier"] = value
    elif field == "prompt-audio":
        usage["prompt_tokens_details"]["audio_tokens"] = value
    else:
        key = "audio_tokens"
        if field == "reasoning":
            key = "reasoning_tokens"
        usage["completion_tokens_details"][key] = value


def _anthropic_field(document, field, value):
    usage = document["usage"]
    if field == "speed":
        usage["speed"] = value
    elif field == "server":
        usage["server_tool_use"] = {
            "web_fetch_requests": value,
            "web_search_requests": 0,
        }
    else:
        usage["output_tokens_details"] = {"thinking_tokens": value}


def _gemini_field(document, field, value):
    usage = document["usageMetadata"]
    if field == "tier":
        usage["serviceTier"] = value
    elif field == "tool-count":
        usage["toolUsePromptTokenCount"] = value
    elif field == "modal-list":
        usage["promptTokensDetails"] = deepcopy(value)
    elif field.endswith("-audio"):
        _audio_breakdown(usage, field, value)
    else:
        _gemini_breakdown(usage, field, value)


def _audio_breakdown(usage, field, value):
    fields = {
        "cache-audio": ("cacheTokensDetails", 10),
        "candidate-audio": ("candidatesTokensDetails", 15),
        "tool-audio": ("toolUsePromptTokensDetails", 0),
    }
    name, count = fields[field]
    usage[name] = [{"modality": value, "tokenCount": count}]


def _gemini_breakdown(usage, field, value):
    detail = {"modality": "TEXT", "tokenCount": 100}
    if field == "modal-type":
        detail["modality"] = value
    elif field == "modal-count":
        detail["tokenCount"] = value
    else:
        usage["cacheTokensDetails"] = [{"modality": "TEXT", "tokenCount": 10}]
        usage["candidatesTokensDetails"] = [{"modality": "TEXT", "tokenCount": 15}]
        usage["toolUsePromptTokensDetails"] = [{"modality": "TEXT", "tokenCount": 0}]
    usage["promptTokensDetails"] = [detail]
