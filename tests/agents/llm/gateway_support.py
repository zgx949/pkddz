"""Synthetic gateway HTTP fixtures; never read a real credential or open a socket."""

import json
from collections import deque
from dataclasses import replace
from decimal import Decimal

import httpx2
from pydantic import SecretStr

from pkddz.agents import AgentIdentity, ProviderRequest, Unpriced, sdk
from pkddz.agents.llm.gateway_profile import GatewayProfile
from pkddz.agents.llm.pydantic_provider import PydanticProvider
from pkddz.agents.llm.sdk_config import SDKConfig
from pkddz.engine import Seat

KEY = "synthetic-item96-private-key"
PARAMS = {
    "chat_completions": {},
    "responses": {"reasoning_effort": "low"},
    "messages": {"thinking": {"type": "disabled"}},
    "generateContent": {"thinking_config": {"thinking_level": "MINIMAL"}},
}


class GatewayAdapter:
    """Native PydanticAI and own-seat history over an exclusively fake transport."""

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
            gateway=_profile(protocol),
            base_url="https://gateway.example",
            api_key=SecretStr(KEY),
        )
        self.http = httpx2.AsyncClient(
            transport=httpx2.MockTransport(self.handle), timeout=60
        )
        self.provider = PydanticProvider(self.config, protocol, self.http)

    async def handle(self, incoming):
        """Consume one explicit script entry per real transport call."""
        self.requests.append(incoming)
        item = self.script.popleft()
        if isinstance(item, BaseException):
            raise item
        if callable(item):
            return await item(incoming)
        status, body = item
        return native_response(self.protocol, incoming, status, body)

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
            tuple(sdk.protocol_tools(self.protocol, self.config.tool_profile)),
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
    if protocol == "chat_completions":
        return chat_reply(name)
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
            {
                "type": "reasoning",
                "id": "reasoning-1",
                "summary": [{"type": "summary_text", "text": "private reasoning"}],
            },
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
                            "thoughtSignature": "c3ludGhldGljLXNpZ25hdHVyZQ==",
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


def native_response(protocol, request, status, body):
    """Return Anthropic SSE through its real native streaming parser."""
    if protocol != "messages" or status != 200:
        return httpx2.Response(status, json=body, request=request)
    initial = {**body, "id": "msg", "type": "message", "model": "mock", "content": []}
    events = [("message_start", {"type": "message_start", "message": initial})]
    events.extend(_content_events(body))
    events.extend(
        [
            ("message_delta", message_delta(body)),
            ("message_stop", {"type": "message_stop"}),
        ]
    )
    content = "".join(
        "event: " + name + "\ndata: " + json.dumps(data) + "\n\n"
        for name, data in events
    )
    return httpx2.Response(
        status,
        text=content,
        headers={"content-type": "text/event-stream"},
        request=request,
    )


def message_delta(body):
    """Keep missing/null usage intact in synthetic native SSE, as on the wire."""
    event = {"type": "message_delta", "delta": {"stop_reason": "tool_use"}}
    if "usage" in body:
        event["usage"] = body["usage"]
    return event


def _content_events(body):
    events = []
    for index, block in enumerate(body["content"]):
        events.extend(_block_events(index, block))
    return events


def _block_events(index, block):
    initial = block
    if block["type"] == "tool_use":
        initial = {**block, "input": {}}
    events = [
        (
            "content_block_start",
            {
                "type": "content_block_start",
                "index": index,
                "content_block": initial,
            },
        )
    ]
    if block["type"] == "tool_use":
        partial = block["input"]
        if not isinstance(partial, str):
            partial = json.dumps(partial)
        events.append(
            (
                "content_block_delta",
                {
                    "type": "content_block_delta",
                    "index": index,
                    "delta": {"type": "input_json_delta", "partial_json": partial},
                },
            )
        )
    events.append(
        ("content_block_stop", {"type": "content_block_stop", "index": index})
    )
    return events


def _profile(protocol):
    if protocol == "chat_completions":
        return None
    return GatewayProfile(
        base_url="https://gateway.example", protocol=protocol, api_key=SecretStr(KEY)
    )


def chat_reply(name):
    """DeepSeek native reasoning and cache hits survive normalization."""
    return {
        "id": "chat",
        "created": 0,
        "object": "chat.completion",
        "model": "synthetic-model",
        "choices": [
            {
                "index": 0,
                "finish_reason": "tool_calls",
                "message": {
                    "role": "assistant",
                    "content": None,
                    "reasoning_content": "private reasoning",
                    "tool_calls": [
                        {
                            "id": "call-1",
                            "type": "function",
                            "function": {"name": name, "arguments": "{}"},
                        }
                    ],
                },
            }
        ],
        "usage": {
            "prompt_tokens": 10,
            "completion_tokens": 2,
            "total_tokens": 12,
            "prompt_cache_hit_tokens": 3,
            "prompt_cache_miss_tokens": 7,
        },
    }
