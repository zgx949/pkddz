"""Arena 真实 SQLite 服务与完整截获的假 DeepSeek HTTP，不接触真实凭据。"""

import json
from dataclasses import dataclass, field

import httpx2
from tests.agents.tooling.tool_support import Clock
from tests.server.bootstrap.serve_support import (
    REFEREE,
    fixture_manifest,
    write_manifest,
)

from pkddz.agents import ProviderRequest
from pkddz.agents.llm import pydantic_models
from pkddz.core import RulesConfig
from pkddz.server.bootstrap.serve_config import load_manifest
from pkddz.server.providers.arena_provider import BotProvider
from pkddz.server.serve import ServeDependencies, create_serve_app
from pkddz.tts import WavImportProvider

KEY = "synthetic-arena-mock-http-only"
HEADERS = {"X-Arena-Request": "1"}
BOT_PLAYERS = ["greedy_bot", "random_bot", "greedy_bot"]


class LocalSpeech:
    """显式测试本地占位录音，任何自由台词均产生合法本地媒体。"""

    def __init__(self, root):
        """与原 fixture 本地 PCM 录音共用缓存目录。"""
        self.root = root
        self.calls = []

    async def synthesize(self, text, voice_id):
        """测试明确选择占位音频，不声称真实合成模型台词。"""
        self.calls.append((text, voice_id))
        provider = WavImportProvider(
            self.root / "audio", {(text, voice_id): self.root / "recording.wav"}
        )
        return await provider.synthesize(text, voice_id)


@dataclass
class FakeDeepSeek:
    """从收到的本席 observation 产生合法工具响应，不读取引擎状态。"""

    requests: list = field(default_factory=list)
    gate: object = None

    async def handle(self, request):
        """全请求由 MockTransport 拦截；调用记录只含合成凭证。"""
        self.requests.append(request)
        if self.gate is not None:
            return await self.gate(request)
        body = json.loads(request.content)
        observation = _observation(body["messages"])
        local = ProviderRequest(
            "fake",
            "call",
            body["model"],
            {},
            ({"role": "user", "observation": observation},),
            (),
        )
        result = await BotProvider("greedy_bot", RulesConfig()).complete(local)
        call = result.calls[0]
        arguments = {**call.arguments, "taunt": "合成模型自由台词"}
        return _response(request, body, call.name, arguments)


def _response(request, body, name, arguments):
    return httpx2.Response(
        200,
        request=request,
        json={
            "id": "fake-deepseek",
            "object": "chat.completion",
            "created": 0,
            "model": body["model"],
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "tool_calls",
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "one",
                                "type": "function",
                                "function": {
                                    "name": name,
                                    "arguments": json.dumps(arguments),
                                },
                            }
                        ],
                    },
                }
            ],
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 10,
                "total_tokens": 110,
                "prompt_cache_hit_tokens": 0,
                "prompt_cache_miss_tokens": 100,
            },
        },
    )


def _observation(messages):
    for message in reversed(messages):
        if message["role"] == "user":
            return json.loads(message["content"])
    raise AssertionError("fake model requires player observation")


async def arena_bundle(
    tmp_path, monkeypatch, *, fake=None, changes=None, wait_stop=None
):
    path, document = fixture_manifest(tmp_path)
    arena = {"ledger_path": "arena-ledger.json", "api_key_env": "PKDDZ_TEST_ARENA_KEY"}
    if changes is not None:
        arena.update(changes)
    document["arena"] = arena
    monkeypatch.delenv("PKDDZ_TEST_ARENA_KEY", raising=False)
    if fake is not None:
        monkeypatch.setenv("PKDDZ_TEST_ARENA_KEY", KEY)
        monkeypatch.setattr(
            pydantic_models,
            "create_http_client",
            lambda: httpx2.AsyncClient(transport=httpx2.MockTransport(fake.handle)),
        )
    speech = LocalSpeech(tmp_path)
    dependencies = ServeDependencies(clock=Clock(), tts=speech, wait_stop=wait_stop)
    bundle = create_serve_app(
        load_manifest(write_manifest(path, document)),
        REFEREE,
        dependencies=dependencies,
    )
    await bundle.start()
    return bundle, speech


def client(bundle, *, host="127.0.0.1", port=8100):
    return httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=bundle.app, client=(host, 12345)),
        base_url=f"http://127.0.0.1:{port}",
        headers=HEADERS,
    )
