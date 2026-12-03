"""Exercise legal Gemini bid/play decisions through engine, audit and ledger offline."""

from dataclasses import replace
from decimal import Decimal

import httpx2
import pytest
from tests.agents.llm.gateway_support import GatewayAdapter
from tests.agents.llm.test_pydantic_missing_usage import (
    messages_usage_response,
    missing_usage,
)
from tests.agents.runtime.base_fixtures import PRICE
from tests.server.arena_support import client
from tests.server.providers.gateway_support import gateway_bundle
from tests.server.providers.test_gateway_roster import finish_gateway
from tests.server.showmatch.showmatch_support import start

from pkddz.agents import ProviderAdmissionError
from pkddz.agents.llm.pydantic_provider import PydanticProvider
from pkddz.server.arena.arena_config import ArenaConfig
from pkddz.server.budget.arena_cost import ArenaLedger
from pkddz.server.providers.arena_provider import BudgetedProvider
from pkddz.store import read_llm_calls


@pytest.mark.parametrize("kind", ["gemini", "claude"])
async def test_missing_usage_executes_both_stages_and_keeps_unknown_evidence(
    tmp_path, monkeypatch, kind
):
    bundle, model, _deepseek = await gateway_bundle(tmp_path, monkeypatch)
    original = model.handle

    async def without_usage(request):
        response = await original(request)
        if kind == "claude":
            return messages_usage_response(request, response, "missing")
        document = response.json()
        document.pop("usageMetadata", None)
        return httpx2.Response(200, request=request, json=document)

    monkeypatch.setattr(model, "handle", without_usage)
    try:
        result = await start(bundle, players=(kind, "greedy_bot", "random_bot"))
        game = await finish_gateway(bundle, result.game_id)
        assert game.status() == "finished" and game.error is None
        async with client(bundle) as http:
            page = (
                await http.get(
                    f"/api/arena/audit/games/{game.game_id}/llm-calls?limit=500"
                )
            ).json()
        check_unknown_calls(bundle, game.game_id, page)
        ledger = bundle.showmatch.session.ledger
        assert (
            ledger.spent is None and ledger.data.games[result.game_id].unpriced_attempts
        )
    finally:
        await bundle.close()


def check_unknown_calls(bundle, game_id, page):
    calls = [
        call
        for call in read_llm_calls(bundle.database.connection, game_id)
        if call.response["accounting"].get("reason") == "unpriced_gateway"
    ]
    assert calls and all(call.response["usage"] is None for call in calls)
    assert all(not call.response["error"] for call in calls)
    entries = [
        entry
        for entry in page["items"]
        if entry["kind"] == "call" and entry["model_id"] == calls[0].request["model_id"]
    ]
    assert {entry["phase"] for entry in entries} == {"bid", "play"}
    assert all(
        entry["input_tokens"] is None and entry["output_tokens"] is None
        for entry in entries
    )
    assert all(entry["cost_usd"] is None for entry in entries)
    assert all(
        not entry["response"]["raw"]["accounting"]["complete"] for entry in entries
    )


@pytest.mark.parametrize("protocol", ["chat_completions", "messages"])
@pytest.mark.parametrize(
    "variant", ["missing", "null", "empty", "input-null", "output-missing"]
)
async def test_priced_missing_usage_retains_strict_reservation(
    tmp_path, protocol, variant
):
    ledger = ArenaLedger(ArenaConfig(ledger_path=tmp_path / "ledger"))
    adapter = GatewayAdapter(protocol)
    config = replace(adapter.config, price=PRICE, budget_limit_enabled=lambda: True)
    native = PydanticProvider(config, adapter.protocol, adapter.http)
    adapter.script.append((200, missing_usage(adapter.protocol, variant)))
    try:
        ledger.create("gateway", Decimal("0.5"))
        provider = BudgetedProvider(native, ledger, "gateway", PRICE)
        with pytest.raises(ProviderAdmissionError, match="缺少实际 usage"):
            await provider.complete(adapter.request())
        assert ledger.spending_blocked and ledger.reserved > 0
        assert len(adapter.requests) == 1
    finally:
        await native.aclose()
        ledger.close()
