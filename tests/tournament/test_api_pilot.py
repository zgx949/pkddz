import asyncio
import socket
from collections import Counter
from dataclasses import replace
from decimal import Decimal
from itertools import chain
from pathlib import Path

import pytest
import yaml

from pkddz.agents import Decision, TokenPrice, Usage, greedy_bot, load_prices
from pkddz.core import RulesConfig
from pkddz.stats import StatsError, snapshot_game
from pkddz.store import (
    LlmCall,
    append_llm_call,
    list_games,
    read_events,
    read_llm_calls,
    transaction,
)
from pkddz.tournament import (
    ConfigError,
    CostSnapshot,
    LoadedTrack,
    RunnerHooks,
    RunResult,
    canonical_bytes,
    create_dealset,
    dealset_id,
    load_track,
    open_track_database,
    rotations,
    run_track,
)
from pkddz.tournament._pilot_report import (
    CallAccounting,
    build_pilot_report,
    preflight_pilot,
    render_pilot_markdown,
    run_live_pilot,
)
from pkddz.tournament.config import AgentConfig, TrackConfig

TEMPLATE = Path(__file__).resolve().parents[2] / "configs/tracks/api_pilot.yaml"
PARAMS = (
    {"reasoning_effort": "low"},
    {"thinking": {"type": "disabled"}},
    {"thinking_config": {"thinking_budget": 0}},
)
PROVIDERS = ("openai", "anthropic", "gemini")
BAD_FINITE_CAPS = (None, True, False, 1, 1.0, Decimal(0), Decimal(-1))
BAD_CAPS = (*BAD_FINITE_CAPS, Decimal("NaN"), Decimal("Infinity"))
SIMULATED_PRICE = TokenPrice(Decimal("1"), Decimal("2"), Decimal("0.5"))


@pytest.fixture(scope="module", autouse=True)
def no_network():
    def denied(*_args, **_kwargs):
        pytest.fail("T23 offline tests must not use network")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(socket.socket, "connect", denied)
        patch.setattr(socket.socket, "connect_ex", denied)
        patch.setattr(socket, "getaddrinfo", denied)
        yield


def make_track(root):
    deals = create_dealset("t23-offline-v1", 2)
    relative = f"data/dealsets/{dealset_id(deals)}.json"
    path = root / relative
    path.parent.mkdir(parents=True)
    path.write_bytes(canonical_bytes(deals))
    ids = tuple(f"simulated_{provider}" for provider in PROVIDERS)
    payload = yaml.safe_load(TEMPLATE.read_text())
    payload.update(
        id="t23_simulated",
        agents=list(ids),
        dealset=relative,
        rules="configs/rules/default.yaml",
        cost_cap_usd="100",
    )
    agents = tuple(make_agent(agent_id, index) for index, agent_id in enumerate(ids))
    return LoadedTrack(
        TrackConfig.model_validate(payload), agents, RulesConfig(), deals, root
    )


def make_agent(agent_id, index):
    return AgentConfig(
        id=agent_id,
        display_name=agent_id,
        provider=PROVIDERS[index],
        model_id=f"synthetic-model-{index}",
        params={**PARAMS[index], "max_output_tokens": 128},
        prompt_version="v1",
        api_key_env=f"PKDDZ_T23_SYNTHETIC_{index}",
        concurrency=1,
        character="",
        voice={},
    )


def prices_for(track):
    return dict.fromkeys((agent.model_id for agent in track.agents), SIMULATED_PRICE)


class FakeBoundary:
    """模拟 provider/审计边界，真实 BotDriver/SQLite；不声称 T20/T21 集成。"""

    def __init__(self, connection, *, failure=False, unknown=False):
        """记录每次确定性调用，费用/耗时完全合成。"""
        self.connection = connection
        self.requests = 0
        self.accounting = []
        self.failure = failure
        self.unknown = unknown

    async def step(self, driver, agent):
        """在 T15 hook 内记录真实日志，再向引擎提交真实动作。"""
        self.requests += 1
        state = driver.engine.state
        turn = state.turn.payload.turn_id
        attempt = f"simulated-{self.requests}"
        usage = Usage(100, 20, 10)
        cost = SIMULATED_PRICE.cost(usage)
        proof_usage, proof_cost = usage, cost
        if self.unknown and self.requests == 1:
            proof_usage, proof_cost = None, None
            cost, usage = Decimal(0), Usage(0, 0)
        call = LlmCall(
            game_id=state.created.game_id,
            turn_id=turn,
            seat=int(state.next_seat),
            agent_id=agent.id,
            request={"attempt_id": attempt, "request_id": f"turn-{turn}"},
            response={"simulation": True},
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cost_usd=float(cost),
            latency_ms=7,
            error=None,
            ts="2026-11-29T00:00:00Z",
        )
        call_id = append_llm_call(self.connection, call)
        self.accounting.append(
            CallAccounting(call_id, attempt, proof_usage, proof_cost)
        )
        if self.failure and self.requests == 1:
            raise RuntimeError("synthetic provider failure")
        decision = greedy_bot(driver.moves())
        if self.requests == 1:
            decision = Decision("INVALID")
        await driver.step(lambda _moves: decision)

    def cost(self, _connection, _track_id):
        """已有局继续，未知费用阻止新局；不使用兼容的零标量。"""
        complete = all(item.cost_usd is not None for item in self.accounting)
        total = sum(
            (item.cost_usd for item in self.accounting if item.cost_usd is not None),
            Decimal(0),
        )
        return CostSnapshot(total, cost_complete=complete)


def play(track, path, **options):
    plan = preflight_pilot(track, prices_for(track), lambda _name: True)
    with open_track_database(path) as database:
        fake = FakeBoundary(database.connection, **options)
        result = asyncio.run(
            run_track(database, track, hooks=RunnerHooks(fake.step, fake.cost))
        )
        with transaction(database.connection):
            games = tuple(
                snapshot_game(
                    game,
                    read_events(database.connection, game.id),
                    read_llm_calls(database.connection, game.id),
                )
                for game in list_games(database.connection)
            )
        report = build_pilot_report(plan, games, result, fake.accounting)
    return report, fake


@pytest.fixture(scope="module")
def played(tmp_path_factory):
    root = tmp_path_factory.mktemp("t23-real-sqlite")
    track = make_track(root)
    report, fake = play(track, root / "pilot.sqlite")
    return track, report, fake


def test_template_static_fail_closed_and_no_factory(tmp_path):
    payload = yaml.safe_load(TEMPLATE.read_text())
    assert TrackConfig.model_validate(payload).cost_cap_usd == 0
    with pytest.raises(FileNotFoundError):
        load_track(TEMPLATE, root=tmp_path)
    assert not (tmp_path / "configs").exists()


@pytest.mark.parametrize("field", ["model_id", "params", "api_key_env"])
@pytest.mark.parametrize("index", range(3))
def test_missing_agent_fields_before_requests(played, field, index):
    track, _, _ = played
    agents = list(track.agents)
    value = {"model_id": "", "params": {}, "api_key_env": ""}[field]
    agents[index] = agents[index].model_copy(update={field: value})
    reject_before_factory(replace(track, agents=tuple(agents)), prices_for(track))


def reject_before_factory(track, prices):
    fake = FakeBoundary(None)
    with pytest.raises(ValueError):
        preflight_pilot(track, prices, lambda _name: True)
        pytest.fail("factory must not be reached")
    assert fake.requests == 0


@pytest.mark.parametrize("cap", BAD_CAPS)
def test_bad_cap_before_requests(played, cap):
    track, _, _ = played
    changed = replace(
        track, config=track.config.model_copy(update={"cost_cap_usd": cap})
    )
    reject_before_factory(changed, prices_for(track))


@pytest.mark.parametrize("exists", [False, None, 1, "synthetic secret"])
def test_credential_callback_must_return_true(played, exists):
    track, _, _ = played
    with pytest.raises(ConfigError, match="存在性") as error:
        preflight_pilot(track, prices_for(track), lambda _name: exists)
    assert "synthetic secret" not in str(error.value)


@pytest.mark.parametrize("index", range(3))
def test_missing_prices_or_output_limit_before_requests(played, index):
    track, _, _ = played
    prices = prices_for(track)
    del prices[track.agents[index].model_id]
    reject_before_factory(track, prices)
    agents = list(track.agents)
    params = dict(agents[index].params)
    del params["max_output_tokens"]
    agents[index] = agents[index].model_copy(update={"params": params})
    reject_before_factory(replace(track, agents=tuple(agents)), prices_for(track))


@pytest.mark.parametrize("value", [True, -1, 0.5, Decimal("NaN"), Decimal("Infinity")])
def test_bad_amounts_and_usage(value):
    with pytest.raises(ValueError):
        CallAccounting(1, "attempt", Usage(1, 1), value)
    with pytest.raises(ValueError):
        TokenPrice(value, Decimal(1), Decimal(1))
    with pytest.raises(ValueError):
        Usage(value, 1)


@pytest.mark.parametrize("field", ("input", "output", "cached_input"))
def test_missing_price_field_before_requests(tmp_path, field):
    price = dict(input="1", output="2", cached_input="0.5")
    del price[field]
    path = tmp_path / "pricing.yaml"
    path.write_text(yaml.safe_dump({"synthetic": price}))
    with pytest.raises(ValueError):
        load_prices(path)


@pytest.mark.parametrize("seat", ("0", "1", "2"))
def test_real_twelve_games_rotations_results_report_and_restart(played, seat):
    track, report, fake = played
    assert report.simulation_complete
    assert report.run == RunResult(12, 0, 0, None)
    assert len(report.games) == len({item.game.id for item in report.games}) == 12
    assert report.plan.dealset_id == dealset_id(track.dealset)
    assert len(report.scoreboard.included_deals) == 2
    assert sum(row.total_score for row in report.scoreboard.rows) == 0
    for deal in track.dealset.deals:
        check_rotation(report, rotations(deal, track.config.agents), seat)
    assert report.total.calls == fake.requests
    assert report.total.input_tokens == fake.requests * 100
    assert report.total.output_tokens == fake.requests * 20
    assert report.total.latency_ms == fake.requests * 7
    assert report.total.illegal == 1
    assert report.total.submissions == fake.requests
    assert report.total.cost_usd == Decimal("0.000135") * fake.requests
    assert sum(item.cost_usd for item in report.providers) == report.total.cost_usd
    text = render_pilot_markdown(report)
    assert "模拟/真实未运行" in text and "AC09 未验证" in text
    for game in report.games:
        assert game.game.id in text
    with open_track_database(track.root / "pilot.sqlite") as database:
        again = asyncio.run(
            run_track(database, track, hooks=RunnerHooks(fake.step, fake.cost))
        )
    skipped = build_pilot_report(report.plan, report.games, again, fake.accounting)
    assert again == RunResult(0, 12, 0, None)
    assert not skipped.simulation_complete
    with pytest.raises(ConfigError, match="未授权"):
        run_live_pilot(report.plan)


def check_rotation(report, expected, seat):
    group = [
        item
        for item in report.games
        if item.game.deal_id.endswith(f":{expected[0].deal.idx}")
    ]
    assert {item.game.perm_idx for item in group} == set(range(6))
    assert set(Counter(item.game.seat_map[seat] for item in group).values()) == {2}
    assert [
        item.game.seat_map
        for item in sorted(group, key=lambda item: item.game.perm_idx)
    ] == [item.seat_map for item in expected]


@pytest.mark.parametrize("mode", ["failure", "unknown"])
def test_real_runner_failure_unknown_keeps_sql_and_not_success(tmp_path, mode):
    track = make_track(tmp_path)
    report, fake = play(track, tmp_path / "failed.sqlite", **{mode: True})
    assert not report.simulation_complete
    assert report.run.unfinished > 0
    assert report.total.calls == fake.requests > 0
    if mode == "unknown":
        assert report.run == RunResult(1, 0, 11, "unknown_cost")
        assert report.total.cost_usd is report.total.input_tokens is None
        assert "incomplete" in render_pilot_markdown(report)
    else:
        assert report.run == RunResult(0, 0, 12, "game_failed")
        assert report.games[0].game.status == "SUSPENDED"


def test_unknown_missing_evidence_short_and_empty(played):
    _, report, fake = played
    unknown = build_pilot_report(report.plan, report.games, report.run)
    assert unknown.total.cost_usd is unknown.total.input_tokens is None
    short = report.games[:-1]
    calls = chain.from_iterable(game.calls for game in short)
    ids = {call.id for call in calls}
    evidence = tuple(item for item in fake.accounting if item.call_id in ids)
    result = build_pilot_report(report.plan, short, RunResult(11, 0, 1, None), evidence)
    assert not result.simulation_complete and result.finished_games == 11
    empty = build_pilot_report(report.plan, (), RunResult(0, 0, 12, "unknown_cost"))
    assert empty.total.cost_usd is None and not empty.simulation_complete


@pytest.mark.parametrize(
    "kind",
    ("duplicate", "foreign_track", "wrong_hash", "wrong_deal", "wrong_turn"),
)
def test_reject_duplicate_or_polluted_games(played, kind):
    _, report, fake = played
    game = report.games[0]
    games = (*report.games, game)
    if kind == "foreign_track":
        game = replace(game, game=game.game.model_copy(update={"track_id": "other"}))
        games = (game, *report.games[1:])
    if kind in ("wrong_hash", "wrong_deal"):
        event = game.events[0]
        field = {"wrong_hash": "dealset_id", "wrong_deal": "deal_id"}[kind]
        event = event.model_copy(
            update={"payload": event.payload.model_copy(update={field: "other"})}
        )
        games = (replace(game, events=(event, *game.events[1:])), *report.games[1:])
    if kind == "wrong_turn":
        call = game.calls[0]
        turns = [event.payload for event in game.events if event.type == "TurnStarted"]
        turn = next(turn for turn in turns if turn.seat != call.seat)
        changed = call.model_copy(update={"turn_id": turn.turn_id})
        games = (replace(game, calls=(changed, *game.calls[1:])), *report.games[1:])
    with pytest.raises((ConfigError, StatsError)):
        build_pilot_report(report.plan, games, report.run, fake.accounting)


def test_duplicate_attempt_not_billed_twice_and_retry_billed(played):
    _, report, fake = played
    game = report.games[0]
    call = game.calls[0]
    original = next(item for item in fake.accounting if item.call_id == call.id)
    duplicate = call.model_copy(
        update={"id": max(item.call_id for item in fake.accounting) + 1}
    )
    games = (replace(game, calls=(*game.calls, duplicate)), *report.games[1:])
    with pytest.raises(ConfigError):
        build_pilot_report(report.plan, games, report.run, fake.accounting)
    proof = replace(original, call_id=duplicate.id)
    same = build_pilot_report(report.plan, games, report.run, (*fake.accounting, proof))
    assert same.total == report.total
    retry_call = duplicate.model_copy(
        update={"request": {**call.request, "attempt_id": "retry"}}
    )
    retry_games = (replace(game, calls=(*game.calls, retry_call)), *report.games[1:])
    retry_evidence = (*fake.accounting, replace(proof, attempt_id="retry"))
    retry = build_pilot_report(report.plan, retry_games, report.run, retry_evidence)
    assert retry.total.calls == report.total.calls + 1
    assert retry.total.cost_usd == report.total.cost_usd + original.cost_usd
