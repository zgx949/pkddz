"""独立于冻结 wire 的供应商设置输入与只写凭据。"""

from typing import Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    field_validator,
    model_validator,
)

from pkddz.agents import controls, model_identifier, provider_url

type ProviderKind = Literal["deepseek", "openai", "claude", "gemini"]
KINDS: tuple[ProviderKind, ...] = ("deepseek", "openai", "claude", "gemini")


class ProviderUpdate(BaseModel):
    """错误不保存输入，密钥从 repr、dump 和 HTTP 投影中排除。"""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)
    kind: ProviderKind
    model_id: str
    base_url: str
    api_key: SecretStr | None = Field(default=None, repr=False, exclude=True)

    @field_validator("model_id")
    @classmethod
    def model_name(cls, value: str) -> str:
        """共享可信型号校验。"""
        return model_identifier(value)

    @field_validator("base_url")
    @classmethod
    def endpoint(cls, value: str) -> str:
        """共享安全 URL 校验。"""
        return provider_url(value)

    @field_validator("api_key")
    @classmethod
    def credential(cls, value: SecretStr | None) -> SecretStr | None:
        """空值保留原凭据；新凭据禁止任何控制字符。"""
        if value is not None and controls(value.get_secret_value()):
            raise ValueError("凭据包含控制字符")
        return value


class ProviderUpdates(BaseModel):
    """一次最多四家且不允许重复，所有字段先验证再发生持久化。"""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    providers: list[ProviderUpdate] = Field(min_length=1, max_length=4)

    @model_validator(mode="after")
    def unique(self) -> Self:
        """重复供应商不能依赖顺序产生隐式覆盖。"""
        if len({item.kind for item in self.providers}) != len(self.providers):
            raise ValueError("供应商重复")
        return self


class ProviderView(BaseModel):
    """公开响应白名单，不能承载 api_key 或凭据路径。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    kind: ProviderKind
    label: str
    protocol: Literal["chat_completions", "responses", "messages", "generate_content"]
    model_id: str
    base_url: str
    configured: bool
    suggested_models: list[str]
    pricing_mode: Literal["priced", "unpriced"]


class ProviderViews(BaseModel):
    """独立服务端响应模型，不加入冻结 wire/schema 导出集合。"""

    model_config = ConfigDict(extra="forbid")
    providers: list[ProviderView]
