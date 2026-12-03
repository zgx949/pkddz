"""S2 原生 PydanticAI + MockTransport 的两阶段离线支撑。"""

import asyncio
import json
from collections import deque

import httpx2

from pkddz.agents import ProviderRequest
from pkddz.agents.llm.pydantic_provider import PydanticProvider
from pkddz.core import RulesConfig
from pkddz.server.providers.arena_provider import BotProvider
from pkddz.store import showmatch

KEY = "synthetic-s2-deepseek-mock-only"


class ScriptedSDK:
    """只替代 HTTP 远端，BaseAgent/PydanticAI/usage 均真实执行。"""

    def __init__(self, landlord=2):
        """固定目标物理地主，保存实际SDK请求与资源。"""
        self.landlord = landlord
        self.requests = []
        self.providers = []
        self.script = deque()
        self.session = None
        self.before = None
        self.observations = []
        self.http_prefixes = []

    def factory(self, config):
        """真实SDK预检后仅将HTTP换成offline MockTransport。"""
        http = httpx2.AsyncClient(
            transport=httpx2.MockTransport(self.handle), timeout=60
        )
        provider = PydanticProvider(config, "chat_completions", http)
        self.providers.append(provider)
        return provider

    async def handle(self, request):
        """验证真实reserve/Started落盘后，按本人信息产生远端响应。"""
        self.requests.append(request)
        body = json.loads(request.content)
        observation = latest_observation(body["messages"])
        self.observations.append(observation)
        self._witness(observation)
        if self.before is not None:
            await self.before(request, observation)
        if self.script:
            item = self.script.popleft()
            if isinstance(item, BaseException):
                raise item
            if callable(item):
                return await item(request, observation)
            return response(request, body, item)
        if observation.get("seat_space") == "physical":
            return self._bid_response(request, body, observation)
        local = ProviderRequest(
            "local",
            "local",
            body["model"],
            {},
            ({"role": "user", "observation": observation},),
            (),
        )
        result = await BotProvider("greedy_bot", RulesConfig()).complete(local)
        call = result.calls[0]
        return response(request, body, (call.name, call.arguments))

    def _witness(self, observation):
        if self.session is not None:
            game = self.session.games[observation["game_id"]]
            journal = showmatch.read_showmatch_journal(game.owner.path)
            reserved = self.session.ledger.game(game.game_id)[2]
            if self.session.ledger.limit_enabled:
                assert reserved > 0
            else:
                assert reserved == 0
            self.http_prefixes.append(
                (game.game_id, journal.records[-1].seq, observation["my_seat"])
            )
            if observation.get("seat_space") == "physical":
                assert journal.records[-1].type == "BidRequestStarted"

    def _bid_response(self, request, body, observation):
        action = "no_rob"
        if observation["phase"] == "call":
            action = "no_call"
            if observation["my_seat"] == self.landlord:
                action = "call"
        return response(request, body, ("submit_bid", {"action": action}))


def latest_observation(messages):
    for item in reversed(messages):
        if item["role"] == "user":
            try:
                value = json.loads(item["content"])
            except ValueError:
                continue
            if isinstance(value, dict) and "game_id" in value:
                return value
    raise AssertionError("HTTP没有真实本人观测")


def response(request, body, tool, *, usage=True, text=""):
    calls = []
    if tool is not None:
        name, arguments = tool
        calls = [
            {
                "id": "one",
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(arguments)},
            }
        ]
    reason = "stop"
    if calls:
        reason = "tool_calls"
    document = {
        "id": "offline-s2",
        "object": "chat.completion",
        "created": 0,
        "model": body["model"],
        "choices": [
            {
                "index": 0,
                "finish_reason": reason,
                "message": {"role": "assistant", "content": text, "tool_calls": calls},
            }
        ],
    }
    if usage:
        document["usage"] = {
            "prompt_tokens": 100,
            "completion_tokens": 10,
            "total_tokens": 110,
            "prompt_cache_hit_tokens": 0,
            "prompt_cache_miss_tokens": 100,
        }
    return httpx2.Response(200, request=request, json=document)


class HTTPGate:
    """取消/迟到响应注入在真实transport内，保留SDK在途生命周期。"""

    def __init__(self, *, swallow=False):
        """门控唯一真实在途HTTP，可选择模拟迟到响应。"""
        self.entered, self.release = asyncio.Event(), asyncio.Event()
        self.swallow = swallow

    async def __call__(self, _request, _observation):
        """在transport内停留，不替代provider预算和审计。"""
        self.entered.set()
        try:
            await self.release.wait()
        except asyncio.CancelledError:
            if not self.swallow:
                raise
            await self.release.wait()
