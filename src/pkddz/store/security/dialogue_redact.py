"""只读对话出口的凭据发现、循环防护和有界 JSON 副本。"""

import json
import re
from collections.abc import Sequence

from pydantic import JsonValue, TypeAdapter

from pkddz.store.security.redact import REDACTED, redact

_ASSIGNMENT = re.compile(
    r"(?i)((?:api[_-]?key|authorization|x-goog-api-key|x-api-key|token|secret|password)"
    r"[\"']?\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|(?:Bearer\s+)?[^\s,;}\]]+)"
)
_BEARER = re.compile(r"(?i)\bBearer\s+([A-Za-z0-9._~+/-]+=*)")
_QUOTES = re.compile(r"\\+([\"'])")
_ENV_PATH = re.compile(
    r"(?:[A-Za-z]:)?[/\\](?:[^\s\"'<>/\\]{1,256}[/\\]){0,32}\.env[.\w-]{0,128}"
)
_LIMIT = 131072
_STRING_LIMIT = 32768
_PARSE_LIMIT = 1048576
_MAX_DEPTH = 32
_MAX_NODES = 4096
_PAIR_LENGTH = 2
# 每个节点预付空值、JSON 标点与一个截断标记的最小开销。
_NODE_COST = 128
_TRUNCATED = "…[内容过大或结构不安全，已截断]"
_JSON = TypeAdapter(JsonValue)
_SECTION_LIMITS = {"request": 49152, "response": 49152, "error": 16384}


def _sensitive(key: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]", "", key.lower())
    return (
        normalized.endswith(("apikey", "token", "secret", "password"))
        or "authorization" in normalized
        or "credential" in normalized
        or normalized in ("envfile", "envpath")
    )


def _pair(value: JsonValue) -> bool:
    return (
        isinstance(value, list)
        and len(value) == _PAIR_LENGTH
        and isinstance(value[0], str)
        and _sensitive(value[0])
    )


def _json_text(value: str) -> bool:
    return value != REDACTED and value.lstrip().startswith(("{", "[", '"'))


def _normal(value: str) -> str:
    return _QUOTES.sub(r"\1", value)


class _Traversal:
    """两个阶段及所有 section 共用节点预算；active 仅表示当前祖先链。"""

    def __init__(self) -> None:
        self.remaining = _MAX_NODES - 1
        self.active: set[int] = set()
        self.complete = True

    def take(self) -> bool:
        if self.remaining <= 0:
            self.complete = False
            return False
        self.remaining -= 1
        return True

    def enter(self, value: JsonValue, depth: int) -> bool:
        if not self.complete:
            return False
        if not self.take() or depth > _MAX_DEPTH:
            self.complete = False
            return False
        if isinstance(value, (dict, list)):
            if id(value) in self.active:
                self.complete = False
                return False
            self.active.add(id(value))
        return True

    def leave(self, value: JsonValue) -> None:
        if isinstance(value, (dict, list)):
            self.active.remove(id(value))


class _Discovery:
    """只扫描预算内节点，先完整确认秘密集合，再允许任何正文输出。"""

    def __init__(self, walk: _Traversal) -> None:
        self.walk = walk
        self.secrets: set[str] = set()
        self.seen: dict[tuple[int, bool], JsonValue] = {}

    def visit(self, value: JsonValue, depth: int = 0, *, secret: bool = False) -> None:
        if not self.walk.enter(value, depth):
            return
        try:
            self.inspect(value, depth, secret=secret)
        finally:
            self.walk.leave(value)

    def inspect(self, value: JsonValue, depth: int, *, secret: bool) -> None:
        if isinstance(value, str):
            self.text(value, depth, secret=secret)
        elif isinstance(value, (dict, list)):
            identity = (id(value), secret)
            if identity in self.seen:
                return
            self.seen[identity] = value
            if isinstance(value, dict):
                self.fields(value, depth, secret=secret)
            else:
                self.items(value, depth, secret=secret)

    def remember(self, value: str) -> None:
        if len(value) > _STRING_LIMIT or not self.walk.take():
            self.walk.complete = False
            return
        if value and value != REDACTED:
            self.secrets.add(value)

    def matches(self, pattern: re.Pattern[str], value: str, group: int) -> None:
        for match in pattern.finditer(value):
            if not self.walk.complete:
                break
            start, end = match.span(group)
            if end - start > _STRING_LIMIT:
                self.walk.complete = False
                break
            self.remember(match.group(group).strip("\"'"))

    def text(self, value: str, depth: int, *, secret: bool) -> None:
        if _json_text(value) and len(value) > _PARSE_LIMIT:
            self.walk.complete = False
            return
        if secret:
            self.remember(value)
        normalized = _normal(value)
        self.matches(_ASSIGNMENT, normalized, 2)
        self.matches(_BEARER, normalized, 1)
        self.matches(_ENV_PATH, normalized, 0)
        if not _json_text(value) or not self.walk.complete:
            return
        try:
            parsed = _JSON.validate_json(value)
        except (ValueError, RecursionError):
            self.walk.complete = False
            return
        self.visit(parsed, depth + 1, secret=secret)

    def fields(self, values: dict[str, JsonValue], depth: int, *, secret: bool) -> None:
        for key, value in values.items():
            if not self.walk.complete:
                break
            self.visit(key, depth + 1)
            self.visit(value, depth + 1, secret=secret or _sensitive(key))

    def items(self, values: list[JsonValue], depth: int, *, secret: bool) -> None:
        if _pair(values):
            self.visit(values[0], depth + 1)
            self.visit(values[1], depth + 1, secret=True)
            return
        for value in values:
            if not self.walk.complete:
                break
            self.visit(value, depth + 1, secret=secret)


class _SafeCopy:
    """有界 JSON 副本；空容器、空文本、键与标记均消耗预算。"""

    def __init__(
        self, secrets: Sequence[str], walk: _Traversal, limit: int = _LIMIT
    ) -> None:
        self.secrets, self.walk, self.remaining = tuple(secrets), walk, limit

    def charge(self, size: int) -> bool:
        if size > self.remaining:
            self.remaining = 0
            return False
        self.remaining -= size
        return True

    def copy(self, value: JsonValue, depth: int = 0) -> JsonValue:
        """深度不随内嵌 JSON 或 section 重置；失败最终由入口封闭。"""
        if not self.charge(_NODE_COST):
            return _TRUNCATED
        if not self.walk.enter(value, depth):
            return _TRUNCATED
        try:
            return self.value(value, depth)
        finally:
            self.walk.leave(value)

    def value(self, value: JsonValue, depth: int) -> JsonValue:
        result = value
        if isinstance(value, str):
            result = self.text(value, depth)
        elif isinstance(value, list):
            result = self.items(value, depth)
        elif isinstance(value, dict):
            result = self.fields(value, depth)
        return result

    def bounded(self, value: str) -> str:
        limit = min(self.remaining, _STRING_LIMIT)
        prefix = value[:limit]
        while len(json.dumps(prefix)) > limit and prefix:
            prefix = prefix[: len(prefix) // 2]
        if prefix != value:
            prefix += _TRUNCATED
        self.charge(len(json.dumps(prefix)))
        return prefix

    def text(self, value: str, depth: int) -> str:
        if _json_text(value):
            if len(value) > _PARSE_LIMIT:
                return _TRUNCATED
            try:
                parsed = _JSON.validate_json(value)
            except (ValueError, RecursionError):
                return _TRUNCATED
            return self.bounded(
                json.dumps(self.copy(parsed, depth + 1), ensure_ascii=False)
            )
        clean = _ASSIGNMENT.sub(r"\1[REDACTED]", _normal(value))
        return self.bounded(str(redact(clean, secrets=self.secrets)))

    def available(self) -> bool:
        return self.remaining >= _NODE_COST and self.walk.complete

    def items(self, values: list[JsonValue], depth: int) -> list[JsonValue]:
        if _pair(values):
            values = [values[0], REDACTED]
        result: list[JsonValue] = []
        for value in values:
            if not self.available():
                result.append(_TRUNCATED)
                break
            result.append(self.copy(value, depth + 1))
        return result

    def fields(self, values: dict[str, JsonValue], depth: int) -> dict[str, JsonValue]:
        result: dict[str, JsonValue] = {}
        ordered = sorted(values.items(), key=lambda pair: pair[0] == "raw")
        for key, value in ordered:
            if not self.available():
                result["_truncated"] = _TRUNCATED
                break
            clean_key = str(self.copy(key, depth + 1))[:256]
            result[clean_key] = self.field(key, value, depth)
        return result

    def field(self, key: str, value: JsonValue, depth: int) -> JsonValue:
        if _sensitive(key):
            return self.copy(REDACTED, depth + 1)
        if key in _SECTION_LIMITS:
            limit = min(self.remaining, _SECTION_LIMITS[key])
            section = _SafeCopy(self.secrets, self.walk, limit)
            result = section.copy(value, depth + 1)
            self.remaining -= limit - section.remaining
            return result
        return self.copy(value, depth + 1)


def redact_dialogue(value: JsonValue, secrets: Sequence[str] = ()) -> JsonValue:
    """完整扫描不可保证时只返回静态标记，避免隐藏分支的凭据在其它字段泄漏。"""
    walk = _Traversal()
    discovery = _Discovery(walk)
    discovery.visit(value)
    if not walk.complete:
        return _TRUNCATED
    # 完整发现后已知全部凭据；展示副本的节点耗尽只截断该部分，不抹去成功元数据。
    result = _SafeCopy((*secrets, *discovery.secrets), _Traversal()).copy(value)
    if len(json.dumps(result)) > _LIMIT:
        return _TRUNCATED
    return result
