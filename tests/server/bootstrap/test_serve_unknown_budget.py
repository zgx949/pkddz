"""Q-027 显式未知余额；既有默认拒绝和所有其它字段保持不变。"""

import httpx2
import pytest
from tests.agents.tooling.tool_support import initial_events
from tests.server.bootstrap.serve_support import REFEREE, fixture_manifest

from pkddz.engine import ObservationError, Seat, build_referee_view, fold
from pkddz.server.bootstrap.serve_config import load_manifest
from pkddz.server.director.referee_models import RefereeSnapshot
from pkddz.server.serve import create_serve_app


def test_unknown_budget_requires_explicit_opt_in_and_preserves_projection():
    state = fold(initial_events())
    agents = {"agent0": {"display_name": "Synthetic"}}
    with pytest.raises(ObservationError):
        build_referee_view(state, budget=None, agents=agents)
    with pytest.raises(ObservationError):
        build_referee_view(
            state, budget=None, agents=agents, allow_unknown_budget=False
        )
    unknown = build_referee_view(
        state, budget=None, agents=agents, allow_unknown_budget=True
    )
    known = build_referee_view(state, budget=state.turn.payload.budget, agents=agents)
    assert unknown["budget"] is None
    assert {key: value for key, value in known.items() if key != "budget"} == {
        key: value for key, value in unknown.items() if key != "budget"
    }
    assert not RefereeSnapshot(None, {}).allow_unknown_budget


async def test_real_unattached_view_is_null_then_attached_uses_public_account(tmp_path):
    path, _ = fixture_manifest(tmp_path)
    bundle = create_serve_app(load_manifest(path), REFEREE)
    await bundle.start()
    try:
        registry = bundle.registry
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(bundle.app),
            base_url="http://localhost",
            headers={"Authorization": f"Bearer {REFEREE}"},
        ) as client:
            response = await client.get("/referee/games/game")
            assert response.status_code == 200
            assert response.json()["budget"] is None
            assert registry.active_budget("game") is None
            assert (
                bundle.snapshot(registry.game("game").engine.state).allow_unknown_budget
                is False
            )
            response = await client.get("/referee/games/game")
            assert response.status_code == 200
            assert response.json()["budget"]["queries_left"] == 16
    finally:
        await bundle.close()


@pytest.mark.parametrize("state", ["suspended", "terminal"])
async def test_historical_detail_has_unknown_budget_and_zero_owned_sql(tmp_path, state):
    path, _ = fixture_manifest(tmp_path)
    bundle = create_serve_app(load_manifest(path), REFEREE)
    await bundle.start()
    if state == "suspended":
        await bundle.registry.suspend_manual("game")
    else:
        await bundle.registry.game("game").engine.fault(1, Seat(0), "timeout")
    await bundle.close()
    replacement = create_serve_app(load_manifest(path), REFEREE)
    await replacement.start()
    statements = []
    replacement.database.connection.set_trace_callback(statements.append)
    try:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(replacement.app),
            base_url="http://localhost",
            headers={"Authorization": f"Bearer {REFEREE}"},
        ) as client:
            response = await client.get("/referee/games/game")
        assert response.status_code == 200
        assert response.json()["budget"] is None
        assert replacement.registry.active_budget("game") is None
        assert statements == []
    finally:
        replacement.database.connection.set_trace_callback(None)
        await replacement.close()
