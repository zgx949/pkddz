"""Synthetic gateway HTTP fixtures; never read a real credential or open a socket."""

import json
from collections import deque
from dataclasses import replace
from decimal import Decimal

import httpx2
from pydantic import SecretStr

from pkddz.agents import AgentIdentity, ProviderRequest, Unpriced
from pkddz.agents.gateway_native import GatewayClaudeProvider, GatewayGeminiProvider
from pkddz.agents.gateway_profile import GatewayProfile
from pkddz.agents.responses_agent import ResponsesProvider
from pkddz.agents.sdk_config import SDKConfig
from pkddz.agents.sdk_http import SDKHTTP
from pkddz.engine import Seat

KEY = "synthetic-item96-private-key"
CLASSES = {
    "responses": ResponsesProvider,
    "messages": GatewayClaudeProvider,
    "generateContent": GatewayGeminiProvider,
}
PARAMS = {
    "responses": {"reasoning_effort": "low"},
    "messages": {"thinking": {"type": "disabled"}},
    "generateContent": {"thinking_config": {"thinking_level": "MINIMAL"}},
}


class GatewayAdapter:
    """Real adapter, guard and native history over an exclusively fake transport."""

    def __init__(self, protocol, profile="play-v1"):
        """Bind only a synthetic private key and an intercepted protocol."""
        self.protocol = protocol
        self.requests = []
        self.script = deque()
        self.config = SDKConfig(
            AgentIdentity("gateway", Seat(2), "physical-2", "synthetic-model"),
            {**PARAMS[protocol], "max_output_tokens": 128},
            "PKDDZ_TEST_GATEWAY_KEY",
            Decimal("1"),
            Unpriced(),
            10,
            tool_profile=profile,
            budget_limit_enabled=lambda: False,
            gateway=GatewayProfile(
                base_url="https://www.heilovehei.com",
                protocol=protocol,
                api_key=SecretStr(KEY),
            ),
        )
        self.http = SDKHTTP.offline(self.config, httpx2.MockTransport(self.handle))
        self.provider = CLASSES[protocol](self.config, self.http)

    async def handle(self, incoming):
        """Consume one explicit script entry per real transport call."""
        self.requests.append(incoming)
        item = self.script.popleft()
        if isinstance(item, BaseException):
            raise item
        if callable(item):
            return await item(incoming)
        status, body = item
        return httpx2.Response(status, json=body, request=incoming)

    def request(self):
        """Use the fixed seat and exactly the session tool schema."""
        return ProviderRequest(
            "logical",
            f"attempt-{len(self.requests)}",
            "synthetic-model",
            self.config.params,
            (
                {"role": "system", "content": "Only your own observation."},
                {
                    "role": "user",
                    "observation": {
                        "game_id": "gateway",
                        "my_seat": 2,
                        "my_hand": "333",
                    },
                },
            ),
            tuple(self.provider.session.tools),
        )

    def continuation(self, incoming, response):
        """Echo the normalized own-seat tool result with its native association."""
        call = response.calls[0]
        return replace(
            incoming,
            attempt_id="second",
            messages=(
                *incoming.messages,
                {
                    "role": "assistant",
                    "content": response.text,
                    "tool_calls": [
                        {
                            "id": call.call_id,
                            "name": call.name,
                            "arguments": call.arguments,
                        }
                    ],
                },
                {
                    "role": "tool",
                    "tool_call_id": call.call_id,
                    "name": call.name,
                    "result": {"ok": True},
                },
            ),
        )

    def body(self):
        """Inspect the actual serialized request sent to MockTransport."""
        return json.loads(self.requests[-1].content)


def reply(protocol, name="get_rules"):
    """Native response shapes include real-probe cache writes and optional omissions."""
    if protocol == "responses":
        return responses_reply(name)
    if protocol == "messages":
        return messages_reply(name)
    return gemini_reply(name)


def responses_reply(name):
    """Native Responses function call and cache-write usage."""
    return {
        "status": "completed",
        "output": [
            {"type": "reasoning", "id": "reasoning-1", "summary": []},
            {
                "type": "function_call",
                "id": "fc-1",
                "call_id": "call-1",
                "name": name,
                "arguments": "{}",
            },
        ],
        "usage": {
            "input_tokens": 10,
            "output_tokens": 2,
            "total_tokens": 12,
            "cache_creation_input_tokens": 7,
            "input_tokens_details": {"cache_write_tokens": 7},
        },
    }


def messages_reply(name):
    """Native Messages signed thinking, tool use and cache usage."""
    return {
        "role": "assistant",
        "stop_reason": "tool_use",
        "content": [
            {
                "type": "thinking",
                "thinking": "private reasoning",
                "signature": "synthetic-signature",
            },
            {"type": "tool_use", "id": "call-1", "name": name, "input": {}},
        ],
        "usage": {
            "input_tokens": 10,
            "output_tokens": 2,
            "cache_creation_input_tokens": 7,
            "cache_read_input_tokens": 3,
        },
    }


def gemini_reply(name):
    """Native signed Part with no optional thoughts/cache usage fields."""
    return {
        "candidates": [
            {
                "finishReason": "STOP",
                "content": {
                    "role": "model",
                    "parts": [
                        {
                            "thoughtSignature": "synthetic-signature",
                            "functionCall": {"name": name, "args": {}},
                        }
                    ],
                },
            }
        ],
        "usageMetadata": {
            "promptTokenCount": 10,
            "candidatesTokenCount": 2,
            "totalTokenCount": 12,
        },
    }
