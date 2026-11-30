"""只读对话出口的凭据字段、嵌入 JSON 与字符预算保护。"""

import json
import re
from collections.abc import Sequence

from pydantic import JsonValue, TypeAdapter

from pkddz.store.redact import REDACTED, redact

_ASSIGNMENT = re.compile(
    r"(?i)((?:api[_-]?key|authorization|x-api-key|token|secret|password)"
    r"[\"']?\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|(?:Bearer\s+)?[^\s,;}\]]+)"
)
_LIMIT = 131072
_STRING_LIMIT = 32768
_MAX_DEPTH = 32
_TRUNCATED = "…[内容过大，已截断]"
_JSON = TypeAdapter(JsonValue)
_SECTION_LIMITS = {"request": 49152, "response": 49152, "error": 16384}


def _sensitive(key: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]", "", key.lower())
    return (
        normalized.endswith(("apikey", "token", "secret", "password"))
        or "authorization" in normalized
        or "credential" in normalized
    )


def _parsed(value: str) -> JsonValue:
    try:
        return _JSON.validate_json(value)
    except (ValueError, RecursionError):
        return None


def _strings(value: JsonValue) -> list[str]:
    if isinstance(value, str):
        values = [value]
        if value.lower().startswith("bearer "):
            values.append(value.partition(" ")[2])
        return values
    if isinstance(value, list):
        return _flatten([_strings(item) for item in value])
    if isinstance(value, dict):
        return _strings(list(value.values()))
    return []


def _flatten(groups: list[list[str]]) -> list[str]:
    result: list[str] = []
    for group in groups:
        result.extend(group)
    return result


def _credentials(value: JsonValue) -> list[str]:
    if isinstance(value, str):
        return _text_credentials(value)
    if isinstance(value, list):
        return _flatten([_credentials(item) for item in value])
    if isinstance(value, dict):
        return _flatten([_field_credentials(key, item) for key, item in value.items()])
    return []


def _text_credentials(value: str) -> list[str]:
    parsed = _parsed(value)
    if isinstance(parsed, (dict, list)):
        return _credentials(parsed)
    return [match.group(2).strip("\"'") for match in _ASSIGNMENT.finditer(value)]


def _field_credentials(key: str, value: JsonValue) -> list[str]:
    if _sensitive(key):
        return _strings(value)
    return _credentials(value)


class _SafeCopy:
    """每条独立预算；先发现所有凭据，再递归复制，截断带明确提示。"""

    def __init__(self, secrets: Sequence[str], limit: int = _LIMIT) -> None:
        self.secrets = tuple(secrets)
        self.remaining = limit

    def copy(self, value: JsonValue, depth: int = 0) -> JsonValue:
        """容器和单个正文均有上限，正常对话与工具参数保持结构。"""
        if self.remaining <= 0 or depth > _MAX_DEPTH:
            return _TRUNCATED
        if isinstance(value, str):
            return self.text(value, depth)
        if isinstance(value, list):
            return self.items(value, depth)
        result = value
        if isinstance(value, dict):
            result = self.fields(value, depth)
        self.remaining -= 8
        return result

    def text(self, value: str, depth: int) -> str:
        parsed = _parsed(value)
        if isinstance(parsed, (dict, list)):
            return json.dumps(self.copy(parsed, depth + 1), ensure_ascii=False)
        clean = _ASSIGNMENT.sub(r"\1[REDACTED]", value)
        clean = str(redact(clean, secrets=self.secrets))
        limit = min(self.remaining, _STRING_LIMIT)
        self.remaining -= min(len(clean), limit)
        if len(clean) > limit:
            return clean[:limit] + _TRUNCATED
        return clean

    def items(self, values: list[JsonValue], depth: int) -> list[JsonValue]:
        result: list[JsonValue] = []
        for value in values:
            if self.remaining <= 0:
                result.append(_TRUNCATED)
                break
            result.append(self.copy(value, depth + 1))
        return result

    def fields(self, values: dict[str, JsonValue], depth: int) -> dict[str, JsonValue]:
        result: dict[str, JsonValue] = {}
        ordered = sorted(values.items(), key=lambda pair: pair[0] == "raw")
        for key, value in ordered:
            if self.remaining <= 0:
                result["_truncated"] = _TRUNCATED
                break
            clean_key = str(redact(key, secrets=self.secrets))[:256]
            self.remaining -= len(clean_key)
            result[clean_key] = self.field(key, value, depth)
        return result

    def field(self, key: str, value: JsonValue, depth: int) -> JsonValue:
        if _sensitive(key):
            self.remaining -= len(REDACTED)
            return REDACTED
        if key in _SECTION_LIMITS:
            limit = min(self.remaining, _SECTION_LIMITS[key])
            section = _SafeCopy(self.secrets, limit)
            result = section.copy(value, depth + 1)
            self.remaining -= limit - section.remaining
            return result
        return self.copy(value, depth + 1)


def redact_dialogue(value: JsonValue, secrets: Sequence[str] = ()) -> JsonValue:
    """遮蔽凭据字段及其在其它文本的重复值；不读取环境或修改日志。"""
    discovered = _credentials(value)
    return _SafeCopy((*secrets, *discovered)).copy(value)
