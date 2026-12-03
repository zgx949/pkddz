from decimal import Decimal

import httpx2
import pytest
from tests.server.arena_support import (
    BOT_PLAYERS,
    FakeDeepSeek,
    arena_bundle,
    client,
)

from pkddz.agents.llm import pydantic_models
from pkddz.engine import GameStatus
from pkddz.server.runtime.runtime_registry import GameRuntime
from pkddz.store import read_events


def _failing_starts(original, count):
    remaining = list(range(count))

    async def start(runtime):
        if remaining:
            remaining.pop()
            raise OSError("synthetic-sensitive-start-failure")
        return await original(runtime)

    return start


@pytest.mark.parametrize("failures", [1, 2])
async def test_rejected_start_keeps_true_history_and_admits_next_create(
    tmp_path, monkeypatch, failures
):
    fake = FakeDeepSeek()
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=fake)
    monkeypatch.setattr(
        GameRuntime, "start", _failing_starts(GameRuntime.start, failures)
    )
    rejected = []
    try:
        async with client(bundle) as http:
            for _attempt in range(failures):
                rejected.append(await _rejected_start(bundle, http))
            created = await http.post(
                "/api/arena/games", json={"players": BOT_PLAYERS, "seed": 61}
            )
            assert created.status_code == 201
            assert created.json()["active_game_id"] not in rejected
            assert bundle.arena.current == created.json()["active_game_id"]
            assert not fake.requests and bundle.arena.ledger.committed == 0
            for game_id in rejected:
                assert _fact_types(bundle, game_id) == ["GameCreated", "Dealt"]
    finally:
        await bundle.close()


async def _rejected_start(bundle, http):
    response = await http.post("/api/arena/games", json={"seed": 60})
    assert response.status_code == 503
    assert response.json() == {"detail": "Resource unavailable"}
    assert bundle.arena.current is None and not bundle.arena.lock.locked()
    game_id = next(reversed(bundle.arena.games))
    game = bundle.arena.games[game_id]
    assert game.task.done() and isinstance(game.task.exception(), OSError)
    assert bundle.registry.game(game_id).engine.state.status == GameStatus.DEALT
    assert _fact_types(bundle, game_id) == ["GameCreated", "Dealt"]
    assert bundle.arena.status(game_id)["status"] == "error"
    assert bundle.arena.ledger.committed == 0
    return game_id


def _fact_types(bundle, game_id):
    return [event["type"] for event in read_events(bundle.database.connection, game_id)]


class FailingCleanup(httpx2.MockTransport):
    """实际 inner 可以失败多次，只有成功返回才确认资源释放。"""

    def __init__(self, fake, failures):
        """每个资源独立记录尝试，检查已完成清理不会重复。"""
        super().__init__(fake.handle)
        self.failures = failures
        self.close_calls = 0
        self.closed = False

    async def aclose(self):
        """模拟底层可恢复清理失败，不参考 wrapper 的 closed 状态。"""
        self.close_calls += 1
        if self.close_calls <= self.failures:
            raise OSError("synthetic-sensitive-inner-failure")
        self.closed = True


async def test_cleanup_retries_failed_inner_and_preserves_completed_owners(
    tmp_path, monkeypatch
):
    fake = FakeDeepSeek()
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=fake)
    inners = [FailingCleanup(fake, count) for count in (0, 2, 0)]
    pending = iter(inners)
    monkeypatch.setattr(
        pydantic_models,
        "create_http_client",
        lambda: httpx2.AsyncClient(transport=next(pending)),
    )
    try:
        result = await bundle.arena.create(("deepseek",) * 3, 60, Decimal("0.50"))
        await bundle.arena.games[result["active_game_id"]].task
        first_owner = await _failed_cleanup(bundle, inners, [1, 1, 0])
        second_owner = await _failed_cleanup(bundle, inners, [1, 2, 0])
        assert first_owner is not second_owner
        await bundle.close()
        assert all(inner.closed for inner in inners)
        assert [inner.close_calls for inner in inners] == [1, 3, 1]
        assert bundle.arena.ledger._closed
        await bundle.close()
        assert [inner.close_calls for inner in inners] == [1, 3, 1]
    finally:
        await bundle.close()


async def _failed_cleanup(bundle, inners, counts):
    with pytest.raises(OSError, match=r"^synthetic-sensitive-inner-failure$"):
        await bundle.close()
    owner = bundle.arena.providers._close_task
    assert owner.done() and isinstance(owner.exception(), OSError)
    assert [inner.close_calls for inner in inners] == counts
    assert not bundle.arena.ledger._closed
    return owner
