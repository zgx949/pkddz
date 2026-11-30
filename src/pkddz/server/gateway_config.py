"""server 层sub2api私有配置；只读显式文件，永不写入环境或公开密钥。"""

import os
import stat
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, SecretStr, ValidationInfo, field_validator

from pkddz.store import JsonObject

type GatewayKind = Literal["openai", "claude", "gemini"]
GATEWAY_KINDS: tuple[GatewayKind, ...] = ("openai", "claude", "gemini")
MODELS = {
    "openai": "gpt-6-luna",
    "claude": "claude-haiku-5-5",
    "gemini": "gemini-3.1-flash-lite-preview",
}
PROTOCOLS = {"openai": "responses", "claude": "messages", "gemini": "generateContent"}
VARIABLES = {
    "openai": "SUB2API_CODEX_API_KEY",
    "claude": "SUB2API_CLAUDE_API_KEY",
    "gemini": "SUB2API_GEMINI_API_KEY",
}
ORIGIN = "https://www.heilovehei.com"
_DIRECTORY_MODE = 0o700
_FILE_MODE = 0o600


class GatewayConfig(BaseModel):
    """清单只接受私有文件路径，origin来自该文件的固定变量。"""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)
    env_file: Path

    @field_validator("env_file")
    @classmethod
    def relative(cls, value: Path, info: ValidationInfo) -> Path:
        """相对路径只依清单基目录解析，不搜索其它.env。"""
        if value.is_absolute():
            return value
        if not isinstance(info.context, dict):
            raise ValueError("网关清单缺少基目录")
        base = info.context.get("base")
        if not isinstance(base, Path):
            raise ValueError("网关清单缺少基目录")
        return base / value


def read_variable(path: Path, name: str) -> str | None:
    """NOFOLLOW/0600/单链接及0700父目录；异常只使用固定消息。"""
    try:
        if stat.S_IMODE(path.parent.stat().st_mode) != _DIRECTORY_MODE:
            raise ValueError("网关凭据目录必须为0700")
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, encoding="utf-8") as source:
            metadata = os.fstat(source.fileno())
            _permissions(metadata)
            values = [_value(line, name) for line in source]
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError):
        raise ValueError("网关凭据文件不可用") from None
    selected = [value for value in values if value is not None]
    if len(selected) > 1:
        raise ValueError("网关配置变量重复")
    if not selected:
        return None
    return selected[0]


def _permissions(metadata: os.stat_result) -> None:
    if (
        not stat.S_ISREG(metadata.st_mode)
        or metadata.st_nlink != 1
        or stat.S_IMODE(metadata.st_mode) != _FILE_MODE
    ):
        raise ValueError("网关凭据必须是0600常规单链接文件")


def _value(line: str, name: str) -> str | None:
    key, separator, value = line.strip().partition("=")
    if not separator or key.strip() != name:
        return None
    value = value.strip()
    if value.startswith(('"', "'")) and value[-1:] == value[:1]:
        value = value[1:-1]
    if not value:
        return None
    if any(character.isspace() for character in value):
        raise ValueError("网关配置变量无效")
    return value


class GatewayCredentials:
    """实例私有SecretStr集合；repr不包含路径或密钥，不发布到环境。"""

    def __init__(self, config: GatewayConfig | None) -> None:
        """仅显式清单启用才读取指定文件，不触碰其它凭据。"""
        self.keys: dict[str, SecretStr] = {}
        if config is None:
            return
        origin = read_variable(config.env_file, "SUB2API_BASE_URL")
        if origin is None or origin.rstrip("/") != ORIGIN:
            raise ValueError("网关origin必须为主人批准的地址")
        for kind in GATEWAY_KINDS:
            value = read_variable(config.env_file, VARIABLES[kind])
            if value is not None:
                self.keys[kind] = SecretStr(value)

    def secrets(self) -> tuple[str, ...]:
        """只供同实例审计脱敏，不返回HTTP或记录日志。"""
        return tuple(key.get_secret_value() for key in self.keys.values())


def gateway_params(kind: str, maximum: int) -> JsonObject:
    """冻结已验证的每家推理选择，输出上限仍来自可信Arena配置。"""
    choices: dict[str, JsonObject] = {
        "openai": {"reasoning_effort": "low"},
        "claude": {"thinking": {"type": "disabled"}},
        "gemini": {"thinking_config": {"thinking_level": "MINIMAL"}},
    }
    return {**choices[kind], "max_output_tokens": maximum}
