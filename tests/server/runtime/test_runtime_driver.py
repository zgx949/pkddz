"""B2 每席稳定窄门、跨真实回合历史与显式工厂准入。"""

import asyncio
import sqlite3
from contextlib import closing
from dataclasses import replace

import pytest
from tests.agents.tooling.tool_support import initial_events
from tests.server.runtime.control_evidence import write_bridge_trace, write_facts
from tests.server.runtime.control_support import (
    ControlHarness,
    response,
    started,
    submit,
)

from pkddz.agents import AgentFault, BaseAgent, ToolInvocation
from pkddz.engine import GameBoundaryError, GameStatus, Seat, build_observation
from pkddz.server import RuntimeController
from pkddz.server.runtime.runtime_driver import GameDriver, _SeatBoundaryGate


@pytest.fixture
async def setup(tmp_path):
    instance = ControlHarness(tmp_path)
    yield instance
    await instance.close()


@pytest.fixture
def foreign_connection(tmp_path):
    with closing(sqlite3.connect(tmp_path / "foreign.sqlite")) as connection:
        yield connection


async def test_initial_view_is_public_projection_and_costs_zero_queries(setup):
    provider = setup.provider()
    game = setup.registry.game("game")
    before = game.turn_runtime().budget.snapshot()
    expected = build_observation(game.engine.state, Seat.LANDLORD, budget=before)
    task = await started(setup, provider)
    observed = provider.requests[0].messages[-1]["observation"]
    assert observed == expected
    assert game.turn_runtime().budget.snapshot() == before
    assert "hands" not in observed and "events" not in observed
    assert len(setup.events()) == 3
    with pytest.raises(GameBoundaryError):
        setup.controller.launch("game")
    await setup.controller.suspend("game")
    assert task.cancelled()


async def test_three_seats_two_real_turns_preserve_agents_gates_and_history(tmp_path):
    instance = ControlHarness(tmp_path, events=initial_events()[:2])
    bridges = []
    try:
        configure_two_rounds(instance, bridges)
        first = instance.providers[("game", Seat.LANDLORD)]
        task = await started(instance, first)
        assert len(instance.factory_calls) == 3
        assert [row[0] for row in bridges] == list(range(1, 8))
        assert len({row[3] for row in bridges}) == 1
        assert bridges[0][1] is not bridges[3][1]
        assert bridges[0][2] is not bridges[3][2]
        await assert_old_bridge_isolated(instance, bridges[0][1])
        assert_seat_histories(instance)
        await instance.controller.suspend("game")
        assert task.cancelled()
        write_facts(instance, "two-round-facts", tasks=(task,))
        write_bridge_trace(instance, bridges)
    finally:
        await instance.close()


def configure_two_rounds(instance, bridges):
    scripts = {Seat.LANDLORD: ("3", "PASS"), Seat.FARMER_ONE: ("8", "PASS")}
    scripts[Seat.FARMER_TWO] = ("Q", "Q")
    for seat, cards in scripts.items():
        provider = instance.provider(seat, script=scripted_moves(cards))
        provider.on_request = witness(instance, seat, bridges)


def scripted_moves(cards):
    return [response(submit(card)) for card in cards]


def witness(instance, seat, bridges):
    def observe(request):
        gate = instance.gates[("game", seat)]
        game = instance.registry.game("game")
        bridge = gate.bridge
        binding = game.lifecycle().binding
        turn = game.turn_runtime()
        assert bridge.session.game_id is binding.game_id
        assert bridge.turn_id is binding.turn_id is turn.turn_id
        assert bridge.session.seat is binding.seat is seat
        assert bridge.session.tools.engine is binding.engine is game.engine
        assert bridge.session.tools.connection is binding.connection
        assert binding.connection is instance.registry.database.connection
        assert bridge.session.tools.lock is binding.lock is game.tools.lock
        assert bridge.budget is binding.budget is turn.budget
        assert request.messages[-1]["observation"]["budget"]["queries_left"] == 16
        bridges.append((turn.turn_id, bridge, turn, asyncio.current_task()))

    return observe


async def assert_old_bridge_isolated(instance, bridge):
    game = instance.registry.game("game")
    before = game.engine.state
    budget = game.turn_runtime().budget.snapshot()
    await bridge.suspend("old", cause="manual")
    await bridge.resume()
    await bridge.fault(AgentFault("timeout"))
    with pytest.raises(GameBoundaryError):
        await bridge.prepare(ToolInvocation("old", "get_rules", {}))
    with pytest.raises(GameBoundaryError):
        await bridge.dispatch(ToolInvocation("old", "get_rules", {}))
    assert game.engine.state is before
    assert game.turn_runtime().budget.snapshot() == budget


def assert_seat_histories(instance):
    for seat in Seat:
        assert_seat_history(instance, seat)


def assert_seat_history(instance, seat):
    agent = instance.agents[("game", seat)]
    assert isinstance(agent, BaseAgent)
    observations = [m["observation"] for m in agent.history if "observation" in m]
    assert len(observations) >= 2
    assert all(item["my_seat"] == int(seat) for item in observations)
    assert instance.factory_calls.count(("game", seat)) == 1


async def test_mixed_external_seat_stops_cleanly_and_other_game_is_independent(setup):
    setup.external.add(("game", Seat.FARMER_ONE))
    setup.provider(script=[response(submit())])
    other = setup.provider(game_id="other")
    other_task = await started(setup, other, "other")
    task = setup.controller.launch("game")
    state = await task
    assert state.next_seat is Seat.FARMER_ONE
    assert state.status == GameStatus.PLAYING
    assert await setup.controller.launch("game") is state
    assert setup.factory_calls.count(("game", Seat.FARMER_ONE)) == 1
    assert not other_task.done()
    await setup.controller.suspend("game")
    assert setup.registry.game("other").engine.state.status == GameStatus.PLAYING


@pytest.mark.parametrize("wrong", ["game", "seat", "connection", "result"])
async def test_factory_bad_identity_database_and_result_are_rejected(
    setup, wrong, foreign_connection
):
    def factory(runtime, seat, boundary):
        agent = setup.factory(runtime, seat, boundary)
        if wrong == "result":
            return object()
        config = agent.audit.config
        identity = config.identity
        if wrong == "game":
            identity = replace(identity, game_id="other")
        if wrong == "seat":
            identity = replace(identity, seat=Seat.FARMER_ONE)
        connection = config.connection
        if wrong == "connection":
            connection = foreign_connection
        agent.audit.config = replace(config, identity=identity, connection=connection)
        return agent

    controller = RuntimeController(setup.registry, factory, setup.controller._policy)
    with pytest.raises(GameBoundaryError):
        await controller.launch("game")
    assert setup.events()[-1]["type"] == "TurnStarted"


async def test_unbound_gate_rejects_all_protocol_operations(setup):
    game = setup.registry.game("game")
    driver = GameDriver(game, setup.factory, setup.controller._policy, lambda: True)
    gate = _SeatBoundaryGate(driver, Seat.LANDLORD)
    with pytest.raises(GameBoundaryError):
        gate.execution_scope()
    call = ToolInvocation("unbound", "get_rules", {})
    for operation in (gate.prepare(call), gate.dispatch(call), gate.resume()):
        with pytest.raises(GameBoundaryError):
            await operation
    with pytest.raises(GameBoundaryError):
        await gate.suspend("unbound", cause="manual")
    with pytest.raises(GameBoundaryError):
        await gate.fault(AgentFault("timeout"))
    with pytest.raises(GameBoundaryError):
        gate.rebind(game.turn_runtime())


async def test_bound_gate_rebind_cannot_run_outside_unique_loop_or_in_flight(setup):
    provider = setup.provider()
    provider.on_request = in_flight_rebind(setup)
    await started(setup, provider)
    gate = setup.gates[("game", Seat.LANDLORD)]
    bridge = gate.bridge
    with pytest.raises(GameBoundaryError):
        gate.rebind(setup.registry.game("game").turn_runtime())
    await setup.controller.suspend("game")
    assert gate.bridge is bridge
    assert gate.owns_suspension()


def in_flight_rebind(instance):
    def check(request):
        del request
        gate = instance.gates[("game", Seat.LANDLORD)]
        with pytest.raises(GameBoundaryError):
            gate.rebind(instance.registry.game("game").turn_runtime())

    return check
