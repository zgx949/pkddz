"""真实官方 SDK 的固定竞叫声明和三家网络前静态拒绝。"""

from dataclasses import replace
from decimal import Decimal

import httpx2
import pytest

from pkddz.agents.agent_cost import TokenPrice
from pkddz.agents.agent_types import AgentIdentity, ProviderRequest
from pkddz.agents.anthropic_agent import AnthropicProvider
from pkddz.agents.bid_schema import export_bid_openai_tools
from pkddz.agents.deepseek_agent import DeepSeekProvider
from pkddz.agents.gemini_agent import GeminiProvider
from pkddz.agents.openai_agent import OpenAIProvider
from pkddz.agents.sdk_config import SDKConfig
from pkddz.agents.sdk_http import SDKHTTP
from pkddz.agents.sdk_json import SDKError
from pkddz.engine import Seat


def config():
    return SDKConfig(
        AgentIdentity("bid", Seat(2), "physical-2", "synthetic-deepseek"),
        {"max_output_tokens": 32},
        "PKDDZ_TEST_S2_PROFILE",
        Decimal("0.5"),
        TokenPrice(Decimal("0.3"), Decimal("1.2"), Decimal("0.3")),
        10,
        tool_profile="bid-v1",
    )


@pytest.mark.parametrize(
    "provider", [OpenAIProvider, AnthropicProvider, GeminiProvider]
)
def test_other_providers_reject_bid_before_missing_key_or_http(provider, monkeypatch):
    monkeypatch.delenv("PKDDZ_TEST_S2_PROFILE", raising=False)
    with pytest.raises(ValueError, match="仅支持 play-v1"):
        provider.preflight(config())
    with pytest.raises(ValueError, match="仅支持 play-v1"):
        provider(config(), None)


@pytest.mark.parametrize("tamper", ["profile", "schema", "request-schema"])
async def test_deepseek_fixed_bid_profile_rejects_tampering_before_http(
    monkeypatch, tamper
):
    monkeypatch.setenv("PKDDZ_TEST_S2_PROFILE", "synthetic-offline-profile-key")
    requests = []
    transport = httpx2.MockTransport(requests.append)
    checked = DeepSeekProvider.preflight(config())
    provider = DeepSeekProvider(checked, SDKHTTP.offline(checked, transport))
    tools = export_bid_openai_tools()
    request = ProviderRequest(
        "r", "a", checked.identity.model_id, checked.params, (), tuple(tools)
    )
    if tamper == "profile":
        provider.session.config = replace(checked, tool_profile="play-v1")
    elif tamper == "schema":
        provider.session.tools[0]["function"] = {"name": "forbidden"}
    else:
        request = replace(request, tools=())
    try:
        with pytest.raises(SDKError):
            await provider.complete(request)
        assert requests == []
    finally:
        await provider.aclose()
