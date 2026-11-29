import asyncio
import json
from decimal import Decimal

import httpx2
import pytest
from tests.server.arena_support import (
    BOT_PLAYERS,
    HEADERS,
    FakeDeepSeek,
    arena_bundle,
    client,
)

from pkddz.agents import BaseAgent, sdk
from pkddz.engine import GameStatus
from pkddz.store import read_events


@pytest.mark.parametrize("end", ["finished", "pause", "stop"])
async def test_tts_wait_keeps_fact_status_and_next_poll_reaches_final_snapshot(
    tmp_path, monkeypatch, end
):
    bundle, speech = await arena_bundle(tmp_path, monkeypatch)
    entered, release = asyncio.Event(), asyncio.Event()
    original = speech.synthesize

    async def gated(text, voice):
        entered.set()
        await release.wait()
        return await original(text, voice)

    monkeypatch.setattr(speech, "synthesize", gated)
    pending = None
    try:
        result = await bundle.arena.create(tuple(BOT_PLAYERS), 60, Decimal("0.50"))
        game_id = result["active_game_id"]
        runtime = bundle.registry.game(game_id)
        await _first_action(runtime)
        pending = asyncio.create_task(bundle.arena.live(game_id))
        await entered.wait()
        final = await _end_game(bundle, game_id, end)
        release.set()
        first = await pending
        _assert_snapshot(first, final.events[-1].seq)
        second = await bundle.arena.live(game_id)
        _assert_final(second, final, end)
    finally:
        release.set()
        if pending is not None:
            await asyncio.gather(pending, return_exceptions=True)
        await bundle.close()


async def _first_action(runtime):
    for _index in range(1000):
        if _has_action(runtime):
            return
        await asyncio.sleep(0)
    raise AssertionError("No first action")


def _has_action(runtime):
    return any(event.type == "ActionPlayed" for event in runtime.engine.state.events)


async def _end_game(bundle, game_id, end):
    if end == "finished":
        await bundle.arena.games[game_id].task
    else:
        await bundle.arena.control(game_id, end)
    return bundle.registry.game(game_id).engine.state


def _assert_snapshot(value, final_seq):
    if value["status"] == "finished":
        assert value["state"]["result"] is not None and value["seq"] == final_seq
    else:
        assert value["status"] == "running" and value["state"]["status"] == "PLAYING"
    assert max(clip["event_seq"] for clip in value["timeline"]["clips"]) <= value["seq"]


def _assert_final(value, final, end):
    expected = {"finished": "finished", "pause": "paused", "stop": "stopped"}[end]
    assert (
        value["status"] == expected and value["state"]["status"] == final.status.value
    )
    assert value["seq"] == final.events[-1].seq and value["thinking_seat"] is None
    assert max(clip["event_seq"] for clip in value["timeline"]["clips"]) == value["seq"]
    if end == "finished":
        assert value["state"]["result"] is not None
    else:
        assert final.events[-1].type == "TurnSuspended"


@pytest.mark.parametrize(
    "actions", [("stop",), ("pause", "stop"), ("pause", "resume", "stop")]
)
async def test_immediate_controls_after_201_need_no_test_yield(
    tmp_path, monkeypatch, actions
):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch)
    try:
        async with client(bundle) as http:
            created = await http.post(
                "/api/arena/games", json={"players": BOT_PLAYERS, "seed": 60}
            )
            assert created.status_code == 201
            game_id = created.json()["active_game_id"]
            assert (
                bundle.registry.game(game_id).engine.state.status == GameStatus.PLAYING
            )
            for action in actions:
                response = await http.post(
                    f"/api/arena/games/{game_id}/{action}", json={}
                )
                assert response.status_code == 200, response.text
            assert response.json()["status"] == "stopped"
            facts = read_events(bundle.database.connection, game_id)
            assert facts[-1]["type"] == "TurnSuspended"
            assert not any(
                event["type"] in ("GameFinished", "GameForfeited") for event in facts
            )
            assert (
                await http.post("/api/arena/games", json={"players": BOT_PLAYERS})
            ).status_code == 201
    finally:
        await bundle.close()


async def test_resume_observes_cached_agent_failure_and_allows_explicit_stop(
    tmp_path, monkeypatch
):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch)
    try:
        result = await bundle.arena.create(tuple(BOT_PLAYERS), 60, Decimal("0.50"))
        game_id = result["active_game_id"]
        await bundle.arena.control(game_id, "pause")
        initial = bundle.arena.games[game_id].task
        monkeypatch.setattr(BaseAgent, "run_turn", failed_turn)
        await bundle.arena.control(game_id, "resume")
        replacement = bundle.arena.games[game_id].task
        assert replacement is not initial
        await asyncio.gather(replacement, return_exceptions=True)
        status = bundle.arena.status(game_id)
        assert status["status"] == "error" and status["error"]
        assert "synthetic-sensitive-failure" not in json.dumps(status)
        assert (await bundle.arena.control(game_id, "stop"))["status"] == "stopped"
        created = await bundle.arena.create(tuple(BOT_PLAYERS), 61, Decimal("0.50"))
        assert created["active_game_id"] != game_id
    finally:
        await bundle.close()


async def failed_turn(_agent, _runtime, _observation, _policy):
    raise OSError("synthetic-sensitive-failure")


@pytest.mark.parametrize(
    "amount",
    [
        "",
        "invalid",
        "1.2.3",
        "1e",
        "0xFF",
        "NaN",
        "sNaN",
        "Infinity",
        "-Infinity",
        "0",
        "-0.1",
        "0.50000000000000000000001",
        False,
        {},
    ],
)
async def test_invalid_cap_is_static_json_before_facts_or_cost(
    tmp_path, monkeypatch, amount
):
    fake = FakeDeepSeek()
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=fake)
    try:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(
                app=bundle.app, client=("127.0.0.1", 12345), raise_app_exceptions=False
            ),
            base_url="http://127.0.0.1:8100",
            headers=HEADERS,
        ) as http:
            response = await http.post(
                "/api/arena/games", json={"cost_cap_usd": amount}
            )
        assert response.status_code == 422
        assert response.headers["content-type"] == "application/json"
        assert response.json() == {"detail": "Invalid request"}
        assert not bundle.arena.games and not bundle.arena.ledger.data.games
        assert not fake.requests and bundle.arena.ledger.committed == 0
    finally:
        await bundle.close()


class ClosingTransport(httpx2.MockTransport):
    """只在真正完成 inner 清理后置位；wrapper.closed 不能冒充本事实。"""

    def __init__(self, fake):
        """保留可观察的资源完成事件与调用次数。"""
        super().__init__(fake.handle)
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.closed = False
        self.close_calls = 0

    async def aclose(self):
        """测试方明确释放才完成真实清理。"""
        self.close_calls += 1
        self.entered.set()
        await self.release.wait()
        self.closed = True


async def test_cancelled_closer_keeps_one_real_cleanup_task_and_ledger(
    tmp_path, monkeypatch
):
    fake = FakeDeepSeek()
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=fake)
    inner = ClosingTransport(fake)
    monkeypatch.setattr(
        sdk.SDKHTTP, "live", lambda: sdk.SDKHTTP.from_transport(inner, owned=True)
    )
    try:
        result = await bundle.arena.create(
            ("deepseek", "greedy_bot", "greedy_bot"), 60, Decimal("0.50")
        )
        await bundle.arena.games[result["active_game_id"]].task
        closer = asyncio.create_task(bundle.close())
        await inner.entered.wait()
        closer.cancel()
        with pytest.raises(asyncio.CancelledError):
            await closer
        owner = bundle.arena.providers._close_task
        assert not owner.done() and inner.close_calls == 1 and not inner.closed
        assert not bundle.arena.ledger._closed
        retry = asyncio.create_task(bundle.close())
        await asyncio.sleep(0)
        assert bundle.arena.providers._close_task is owner
        assert not bundle.arena.ledger._closed
        inner.release.set()
        await retry
        await bundle.close()
        assert owner.done() and inner.closed and inner.close_calls == 1
        assert bundle.arena.ledger._closed
    finally:
        inner.release.set()
        await bundle.close()


async def test_arena_cleanup_keeps_borrowed_inner_open(tmp_path, monkeypatch):
    fake = FakeDeepSeek()
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=fake)
    inner = ClosingTransport(fake)
    monkeypatch.setattr(
        sdk.SDKHTTP, "live", lambda: sdk.SDKHTTP.from_transport(inner, owned=False)
    )
    try:
        result = await bundle.arena.create(
            ("deepseek", "greedy_bot", "greedy_bot"), 60, Decimal("0.50")
        )
        await bundle.arena.games[result["active_game_id"]].task
        await bundle.close()
        assert inner.close_calls == 0 and not inner.closed
    finally:
        inner.release.set()
        await inner.aclose()
        await bundle.close()
