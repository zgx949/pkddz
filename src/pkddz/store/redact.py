"""store 边界的递归脱敏：仅使用注入的合成/已加载密钥，不读取环境。"""

import re
from collections.abc import Sequence

from pydantic import JsonValue

from pkddz.store.models import StoreError

REDACTED = "[REDACTED]"
_KEY_PATTERN = re.compile(r"(?<![\w-])(?:sk-[A-Za-z0-9_-]+|AIza[A-Za-z0-9_-]+)")
_AUTH_PATTERN = re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._~+/-]+=*")


def redact(value: JsonValue, *, secrets: Sequence[str] = ()) -> JsonValue:
    """复制 JSON 并遮蔽已知前缀、Bearer 和显式传入密钥。

    Args:
        value: 待落盘或导出的 JSON；不修改原值。
        secrets: 调用方已加载的密钥明文；空字符串忽略。

    Returns:
        保持 JSON 容器形状的脱敏副本。
    """
    if isinstance(value, str):
        return _redact_text(value, secrets)
    if isinstance(value, list):
        return [redact(item, secrets=secrets) for item in value]
    if isinstance(value, dict):
        return {
            _redact_text(key, secrets): redact(item, secrets=secrets)
            for key, item in value.items()
        }
    return value


def _redact_text(value: str, secrets: Sequence[str]) -> str:
    ordered = sorted(filter(None, secrets), key=len, reverse=True)
    for secret in ordered:
        value = value.replace(secret, REDACTED)
    value = _KEY_PATTERN.sub(REDACTED, value)
    return _AUTH_PATTERN.sub(r"\1[REDACTED]", value)


def validate_scalar_secrets(
    values: Sequence[str | None], secrets: Sequence[str]
) -> None:
    """SQL 标量包含显式密钥时拒绝写入，保留身份键和时间字段的原始语义。

    不将身份键替换为统一占位符，避免不同 request_id 或游戏 ID 被合并。
    错误消息不包含字段值；调用方须在写入事务内或写入前调用。

    Raises:
        StoreError: 任一非空注入密钥出现在待持久化标量中。
    """
    if any(_contains_secret(value, secrets) for value in values):
        raise StoreError("持久化标量包含显式密钥，拒绝写入")


def _contains_secret(value: str | None, secrets: Sequence[str]) -> bool:
    if value is None:
        return False
    return any(secret in value for secret in secrets if secret)
