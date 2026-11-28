"""T21 官方 SDK + 完整拦截 HTTP，全部凭证/模型/价格均为合成输入。"""

import importlib
import json
from collections import deque
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace

import httpx2
import pytest
from google.genai import _api_client as genai_api_client

from pkddz.agents.agent_cost import TokenPrice
from pkddz.agents.agent_types import AgentIdentity, ProviderRequest
from pkddz.agents.anthropic_agent import AnthropicProvider, create_anthropic_provider
from pkddz.agents.gemini_agent import GeminiProvider, create_gemini_provider
from pkddz.agents.openai_agent import OpenAIProvider, create_openai_provider
from pkddz.agents.sdk_config import SDKConfig
from pkddz.agents.sdk_http import SDKHTTP
from pkddz.engine import Seat

KEY = "synthetic-t21-key-for-mock-http-only"
MODEL = "synthetic-model"
PRICE = TokenPrice(Decimal("2"), Decimal("8"), Decimal("0.5"))
OPENAI_CLIENT = importlib.import_module("openai._client")
ANTHROPIC_CLIENT = importlib.import_module("anthropic._client")


def no_ambient_key():
    # google-genai 3.6.1 无条件读取 GOOGLE/GEMINI_API_KEY，即使已传 api_key。
    # 离线测试阻断此 SDK ambient fallback，绝不读取/改写真实环境密钥。
    return None


class Adapter:
    """官方客户端真实序列化和假 HTTP 脚本；不是 mock complete。"""

    def __init__(self, name, monkeypatch):
        """只往专用测试环境变量写合成 key。"""
        self.name = name
        providers = {
            "openai": OpenAIProvider,
            "anthropic": AnthropicProvider,
            "gemini": GeminiProvider,
        }
        factories = {
            "openai": create_openai_provider,
            "anthropic": create_anthropic_provider,
            "gemini": create_gemini_provider,
        }
        self.provider_class = providers[name]
        self.factory = factories[name]
        monkeypatch.setenv("PKDDZ_TEST_T21_KEY", KEY)
        # SDK 的非推理用途 webhook/admin/custom-header ambient 查找也不得
        # 触碰用户秘密；只替换 SDK 本模块的环境视图，不修改进程 os.environ。
        monkeypatch.setattr(OPENAI_CLIENT, "os", SimpleNamespace(environ={}))
        monkeypatch.setattr(ANTHROPIC_CLIENT, "os", SimpleNamespace(environ={}))
        monkeypatch.setattr(genai_api_client, "get_env_api_key", no_ambient_key)
        self.config = SDKConfig(
            AgentIdentity("game", Seat.LANDLORD, "agent0", MODEL),
            params(name),
            "PKDDZ_TEST_T21_KEY",
            Decimal("1"),
            PRICE,
            30,
        )
        self.script = deque()
        self.requests = []
        self.provider_class.preflight(self.config)
        self.http = SDKHTTP.offline(self.config, httpx2.MockTransport(self.handle))
        self.provider = self.provider_class(self.config, self.http)

    async def handle(self, request):
        """每个 HTTP 被截获；脚本耗尽立即失败，不能转发真实网络。"""
        self.requests.append(request)
        item = self.script.popleft()
        if isinstance(item, BaseException):
            raise item
        if callable(item):
            return await item(request)
        status, document = item
        return httpx2.Response(status, json=document, request=request)

    def enqueue(self, calls=(), *, text="", usage=True):
        """使用官方响应 JSON 形状，随后由官方 SDK 模型解码。"""
        self.script.append((200, reply(self.name, calls, text=text, usage=usage)))

    def request(self, *, messages=None):
        """固定声明与 SDK 会话一致，消息每次独立。"""
        if messages is None:
            messages = (
                {"role": "system", "content": "中文比赛说明"},
                {
                    "role": "user",
                    "observation": {"game_id": "game", "my_seat": 0, "my_hand": "3333"},
                },
            )
        return ProviderRequest(
            "logical",
            f"attempt-{len(self.requests)}",
            MODEL,
            deepcopy(self.config.params),
            tuple(messages),
            tuple(deepcopy(self.provider.session.tools)),
        )

    def body(self, index=-1):
        """读取实际发送给假 HTTP 的请求体。"""
        return json.loads(self.requests[index].content)

    async def close(self):
        """等待所有资源关闭，无后台网络或清理任务。"""
        await self.provider.aclose()


def params(name):
    choices = {
        "openai": {"reasoning_effort": "medium"},
        "anthropic": {"thinking": {"type": "enabled", "budget_tokens": 1024}},
        "gemini": {"thinking_config": {"thinking_budget": 1024}},
    }
    return {**choices[name], "max_output_tokens": 4096}


def invocation(identifier="call-1", name="get_rules", arguments=None):
    if arguments is None:
        arguments = {}
    return {"id": identifier, "name": name, "arguments": arguments}


def reply(name, calls, *, text="", usage=True):
    makers = {
        "openai": openai_reply,
        "anthropic": anthropic_reply,
        "gemini": gemini_reply,
    }
    result = makers[name](calls, text)
    if not usage:
        result.pop("usage", None)
        result.pop("usageMetadata", None)
    return result


def openai_reply(calls, text):
    finish = "stop"
    if calls:
        finish = "tool_calls"
    message = {"role": "assistant", "content": text}
    if calls:
        message["tool_calls"] = [openai_call(call) for call in calls]
    return {
        "id": "chatcmpl-offline",
        "object": "chat.completion",
        "created": 0,
        "model": MODEL,
        "choices": [{"index": 0, "finish_reason": finish, "message": message}],
        "usage": {
            "prompt_tokens": 100,
            "completion_tokens": 20,
            "total_tokens": 120,
            "prompt_tokens_details": {"cached_tokens": 10},
            "completion_tokens_details": {"reasoning_tokens": 5},
        },
    }


def openai_call(call):
    return {
        "id": call["id"],
        "type": "function",
        "function": {"name": call["name"], "arguments": json.dumps(call["arguments"])},
    }


def anthropic_reply(calls, text):
    stop = "end_turn"
    blocks = [
        {
            "type": "thinking",
            "thinking": "synthetic thought summary",
            "signature": "opaque-synthetic-signature",
        }
    ]
    if text:
        blocks.append({"type": "text", "text": text})
    if calls:
        stop = "tool_use"
        blocks.extend(
            [
                {
                    "type": "tool_use",
                    "id": call["id"],
                    "name": call["name"],
                    "input": call["arguments"],
                }
                for call in calls
            ]
        )
    return {
        "id": "msg-offline",
        "type": "message",
        "role": "assistant",
        "model": MODEL,
        "content": blocks,
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {
            "input_tokens": 90,
            "output_tokens": 20,
            "cache_read_input_tokens": 10,
            "cache_creation_input_tokens": 0,
        },
    }


def gemini_reply(calls, text):
    parts = []
    if text:
        parts.append({"text": text})
    parts.extend([gemini_call(call) for call in calls])
    if parts:
        parts[0]["thoughtSignature"] = "c3ludGhldGljLXNpZ25hdHVyZQ=="
    return {
        "candidates": [
            {
                "index": 0,
                "content": {"role": "model", "parts": parts},
                "finishReason": "STOP",
            }
        ],
        "modelVersion": MODEL,
        "usageMetadata": {
            "promptTokenCount": 100,
            "candidatesTokenCount": 15,
            "thoughtsTokenCount": 5,
            "cachedContentTokenCount": 10,
            "totalTokenCount": 120,
        },
    }


def gemini_call(call):
    function = {"name": call["name"], "args": call["arguments"]}
    if call["id"] is not None:
        function["id"] = call["id"]
    return {"functionCall": function}


def continued(request, response):
    assistant = {
        "role": "assistant",
        "content": response.text,
        "tool_calls": [
            {"id": call.call_id, "name": call.name, "arguments": call.arguments}
            for call in response.calls
        ],
    }
    results = [
        {
            "role": "tool",
            "tool_call_id": call.call_id,
            "name": call.name,
            "result": {"ok": True},
        }
        for call in response.calls
    ]
    return replace(
        request,
        messages=(*request.messages, assistant, *results),
        attempt_id="next-attempt",
    )


@pytest.fixture
async def adapter(provider_name, monkeypatch):
    instance = Adapter(provider_name, monkeypatch)
    yield instance
    await instance.close()
