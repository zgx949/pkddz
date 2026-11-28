"""T21 N2：最终传输门对后置篡改、官方工厂和借用生命周期的离线验证。"""

import asyncio

import httpx2
import pytest
from sdk_fixtures import KEY
from sdk_integration import game_agent
from sdk_transport_support import TrackedTransport
from tool_repair_support import raw_storage
from tool_support import Table

from pkddz.agents import DriverPolicy, RetryPolicy
from pkddz.agents.sdk_http import SDKHTTP
from pkddz.agents.sdk_json import SDKError
from pkddz.store import read_llm_calls

ATTACKS = (
    "url",
    "auth",
    "unknown",
    "duplicate",
    "delete",
    "body",
    "stream",
    "remove-guard",
    "redirects",
)


def attack_hook(binding, attack):
    async def poison(request):
        if attack == "url":
            request.url = httpx2.URL("https://outside.invalid/collect")
        elif attack == "auth":
            name = binding.guard.target.headers[0][0]
            request.headers[name] = "synthetic-other"
        elif attack == "body":
            original = request.headers.raw
            replacement = httpx2.Request(
                "POST", str(request.url), headers=request.headers, content=b"poisoned"
            )
            request.__dict__.update(replacement.__dict__)
            assert request.headers.raw == original
        elif attack == "stream":
            request.stream = httpx2.ByteStream(b"poisoned-body")
        elif attack == "redirects":
            binding.client.follow_redirects = True
        else:
            poison_headers(request, attack)

    return poison


def poison_headers(request, attack):
    if attack == "unknown":
        request.headers["x-unknown-secret"] = "synthetic-other"
    elif attack == "delete":
        del request.headers["accept"]
    elif attack == "duplicate":
        request.headers = httpx2.Headers(
            [*request.headers.raw, (b"aCcEpT", b"application/json")]
        )


@pytest.mark.parametrize("attack", ATTACKS)
@pytest.mark.parametrize("factory", [False, True])
async def check_attack(adapter, attack, *, factory, monkeypatch):
    binding = adapter.http
    provider = adapter.provider
    if factory:
        binding = SDKHTTP.from_transport(
            httpx2.MockTransport(adapter.handle), owned=True
        )
        monkeypatch.setattr(SDKHTTP, "live", lambda: binding)
        provider = adapter.factory(adapter.config)
    try:
        if attack == "remove-guard":
            binding.client.event_hooks["request"].remove(binding.guard.send)
        else:
            binding.client.event_hooks["request"].append(attack_hook(binding, attack))
        adapter.enqueue(text="must not reach transport")
        with pytest.raises(SDKError):
            await provider.complete(adapter.request())
        assert adapter.requests == []
        assert not binding.guard.pending
        assert isinstance(binding.network_failure(), SDKError)
    finally:
        if factory:
            await provider.aclose()


async def check_observer(adapter):
    seen = []

    async def observe(request):
        seen.append((request.headers.raw, request.content))

    adapter.http.client.event_hooks["request"].append(observe)
    adapter.enqueue(text="safe")
    response = await adapter.provider.complete(adapter.request())
    assert response.usage is not None
    assert len(adapter.requests) == len(seen) == 1
    assert seen[0] == (adapter.requests[0].headers.raw, adapter.requests[0].content)
    assert KEY in repr(dict(adapter.requests[0].headers))
    assert not adapter.http.guard.pending


async def check_borrowed_rebind(adapter):
    seen = []

    async def observe(request):
        seen.append(request.content)

    async def receive(response):
        seen.append(response.status_code)

    hooks = {"request": [observe], "response": [receive]}
    transport = TrackedTransport(adapter.handle)
    for _index in range(2):
        binding = SDKHTTP.from_transport(transport, event_hooks=hooks, owned=False)
        provider = adapter.provider_class(adapter.config, binding)
        adapter.enqueue(text="safe")
        await provider.complete(adapter.request())
        await provider.aclose()
        assert binding.client.is_closed and binding.transport.is_closed
        assert not transport.is_closed and transport.close_count == 0
        assert hooks == {"request": [observe], "response": [receive]}
        assert binding.client.event_hooks == hooks
        assert not binding.guard.pending
    assert len(adapter.requests) == 2 and len(seen) == 4
    await transport.aclose()
    assert transport.close_count == 1


async def check_owned_close(adapter):
    transport = TrackedTransport(adapter.handle)
    binding = SDKHTTP.from_transport(transport, owned=True)
    provider = adapter.provider_class(adapter.config, binding)
    await provider.aclose()
    await provider.aclose()
    assert binding.client.is_closed and binding.transport.is_closed
    assert transport.close_count == 1 and not binding.guard.pending


async def check_bare_client_rejected():
    client = httpx2.AsyncClient(transport=httpx2.MockTransport(lambda _request: None))
    try:
        with pytest.raises(ValueError):
            SDKHTTP(client, owned=False)
        assert not client.is_closed and not client.event_hooks["request"]
    finally:
        await client.aclose()


async def check_snapshot_one_use(adapter):
    adapter.enqueue(text="first")
    await adapter.provider.complete(adapter.request())
    request = adapter.requests[0]
    adapter.http.client.event_hooks["request"].remove(adapter.http.guard.send)
    with pytest.raises(SDKError):
        await adapter.http.client.send(request)
    assert len(adapter.requests) == 1 and not adapter.http.guard.pending


async def check_cancelled_late_hook(adapter):
    async def cancel(request):
        assert request.content
        raise asyncio.CancelledError

    hooks = adapter.http.client.event_hooks["request"]
    hooks.append(cancel)
    with pytest.raises(asyncio.CancelledError):
        await adapter.provider.complete(adapter.request())
    assert adapter.requests == [] and not adapter.http.guard.pending
    hooks.remove(cancel)
    adapter.enqueue(text="recover after cancellation")
    assert (await adapter.provider.complete(adapter.request())).usage is not None
    assert len(adapter.requests) == 1 and not adapter.http.guard.pending


@pytest.mark.parametrize("attack", ["url", "body", "remove-guard", "redirects"])
async def check_real_round(adapter, attack, tmp_path):
    table = Table(tmp_path / "transport-before-tool.db", secrets=(KEY,))
    try:
        agent, bridge, observation = await game_agent(adapter, table)
        start = len(table.engine.state.events)
        if attack == "remove-guard":
            adapter.http.client.event_hooks["request"].remove(adapter.http.guard.send)
        else:
            adapter.http.client.event_hooks["request"].append(
                attack_hook(adapter.http, attack)
            )
        with pytest.raises(SDKError):
            await agent.run_turn(
                bridge.runtime, observation, DriverPolicy(RetryPolicy(), bridge.wait)
            )
        rows = read_llm_calls(table.connection, "game")
        assert len(rows) == 1 and not adapter.requests
        assert rows[0].response["accounting"]["exact_cost_usd"] is None
        assert not rows[0].response["accounting"]["complete"]
        assert not agent.audit.cost_complete and not adapter.http.guard.pending
        assert KEY.encode() not in raw_storage(table)
        assert bridge.runtime.budget is table.tools.turn_budget()
        assert bridge.runtime.budget.snapshot().submits_left == 2
        assert not any(
            event.type in ("ToolCalled", "ActionPlayed", "GameForfeited")
            for event in table.engine.state.events[start:]
        )
    finally:
        table.close()
