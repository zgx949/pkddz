"""四家 PydanticAI 原生模型工厂；每席显式目标、凭据及 HTTP 生命周期。"""

from typing import cast

import httpx2 as httpx
from google.genai.types import HttpRetryOptions
from pydantic_ai.models import Model
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.providers.google import GoogleProvider
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.settings import ModelSettings

from pkddz.agents.audit.agent_messages import object_copy
from pkddz.agents.llm.provider_target import provider_origin
from pkddz.agents.llm.pydantic_anthropic_usage import UsageAnthropicModel
from pkddz.agents.llm.pydantic_usage import (
    UsageChatModel,
    UsageGoogleModel,
    UsageResponsesModel,
)
from pkddz.agents.llm.sdk_config import SDKConfig, credential, positive_int


def create_http_client() -> httpx.AsyncClient:
    """无环境代理、无自动重定向；60 秒请求和10秒连接/写入/池上限。"""
    return httpx.AsyncClient(
        timeout=httpx.Timeout(60.0, connect=10.0, write=10.0, pool=10.0),
        follow_redirects=False,
        trust_env=False,
        event_hooks={"request": [_cap_request_timeout]},
    )


async def _cap_request_timeout(request: httpx.Request) -> None:
    """约束 SDK 每请求覆盖值；调用方更短的超时仍优先。"""
    timeout = request.extensions.setdefault("timeout", {})
    for phase, limit in {
        "connect": 10.0,
        "read": 60.0,
        "write": 10.0,
        "pool": 10.0,
    }.items():
        current = timeout.get(phase)
        if current is None:
            current = limit
        timeout[phase] = min(current, limit)


def create_model(config: SDKConfig, protocol: str, client: httpx.AsyncClient) -> Model:
    """PydanticAI 负责协议与工具 schema；所有 SDK 隐式重试均关闭。"""
    key, name, url = credential(config), config.identity.model_id, config.base_url
    if config.gateway is not None:
        url = config.gateway.base_url
    url = provider_origin(url)
    if protocol == "messages":
        anthropic = AnthropicProvider(base_url=url, api_key=key, http_client=client)
        anthropic.client.max_retries = 0
        return UsageAnthropicModel(name, provider=anthropic)
    if protocol == "generateContent":
        google = GoogleProvider(
            base_url=url,
            api_key=key,
            http_client=client,
            retry_options=HttpRetryOptions(attempts=1),
        )
        return UsageGoogleModel(name, provider=google)
    url += "/v1"
    openai = OpenAIProvider(base_url=url, api_key=key, http_client=client)
    openai.client.max_retries = 0
    if protocol == "responses":
        return UsageResponsesModel(name, provider=openai)
    return UsageChatModel(name, provider=openai)


def model_settings(config: SDKConfig, protocol: str) -> ModelSettings:
    """只映射受控参数；Responses 无持久存储及跨请求 item ID 依赖。"""
    params = config.params
    settings: dict[str, object] = {
        "max_tokens": positive_int(params.get("max_output_tokens")),
        "max_retries": 0,
    }
    if protocol == "responses":
        settings.update(
            openai_store=False,
            openai_send_reasoning_ids=False,
            openai_reasoning_effort=params.get("reasoning_effort", "low"),
        )
    if protocol == "messages" and "thinking" in params:
        settings["anthropic_thinking"] = object_copy(params["thinking"])
    if protocol == "generateContent" and "thinking_config" in params:
        settings["google_thinking_config"] = object_copy(params["thinking_config"])
    return cast(ModelSettings, settings)
