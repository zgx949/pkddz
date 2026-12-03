"""agents 层显式私有网关目标；不读取环境或配置文件。"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from pkddz.agents.llm.provider_target import provider_url


class GatewayProfile(BaseModel):
    """只允许主人批准的 origin，密钥不参与 repr 或 JSON 序列化。"""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)
    base_url: str
    protocol: Literal["responses", "messages", "generateContent"]
    api_key: SecretStr = Field(repr=False, exclude=True)

    @field_validator("base_url")
    @classmethod
    def valid_url(cls, value: str) -> str:
        """可信在线配置仍需通过相同的 origin 校验。"""
        return provider_url(value)
