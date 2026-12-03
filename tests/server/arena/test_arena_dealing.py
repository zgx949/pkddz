"""首发覆盖必须使用真实 SQLite/engine/RefereeTimeline，模型 HTTP 全部截获。"""

import asyncio
import errno
import os
from contextlib import asynccontextmanager
from decimal import Decimal

import pytest
from pydantic import ValidationError
from tests.server.arena_support import BOT_PLAYERS, FakeDeepSeek, arena_bundle, client
from tests.server.bootstrap.serve_support import REFEREE

from pkddz.engine import GameStatus
from pkddz.server.arena.arena_config import ArenaConfig
from pkddz.server.director.referee_files import OverrideWriteError
from pkddz.server.director.referee_models import (
    Overrides,
    OverrideUncertainError,
    RefereeError,
)
from pkddz.server.director.referee_timeline import RefereeTimeline
from pkddz.store import read_events, read_llm_calls

_FAULT_TEXT = "synthetic-initialization-error-never-in-http"


async def _hold_model(_request):
    await asyncio.Event().wait()
    raise AssertionError("held synthetic model must be cancelled")


def _initial_facts(bundle, game_id):
    facts = read_events(bundle.database.connection, game_id)
    assert [event["type"] for event in facts] == ["GameCreated", "Dealt"]
    assert [event["seq"] for event in facts] == [0, 1]
    assert facts[0]["payload"]["rules_version"] == "r1"
    dealt = facts[1]["payload"]
    assert [len(hand) for hand in dealt["hands"]] == [20, 17, 17]
    assert set(dealt["bottom"]) <= set(dealt["hands"][0])
    return facts


class InitializationProbe:
    """只观察公开 save/launch，真实编译和驱动仍由生产入口执行。"""

    def __init__(self, bundle, patcher):
        """保存局部观测与可选门，不改变 engine 或 controller 的实现。"""
        self.bundle, self.previous = bundle, bundle.arena.current
        self.saved, self.launched = [], []
        self.failure = None
        self.entered, self.release = asyncio.Event(), None
        self.after = False
        self.actual_launch = bundle.controller.launch
        patcher.setattr(bundle.controller, "launch", self.launch)
        if bundle.arena.timeline is not None:
            self.actual_save = bundle.arena.timeline.save
            patcher.setattr(bundle.arena.timeline, "save", self.save)

    async def save(self, game_id, document):
        """确认 save 在真实首事实之后、launch/current/201 之前且仅一次。"""
        arena = self.bundle.arena
        assert arena.lock.locked() and arena.current == self.previous
        assert arena.games[game_id].task is asyncio.current_task()
        assert self.bundle.controller.driver_task(game_id) is None
        _initial_facts(self.bundle, game_id)
        assert arena.ledger.reserved == 0 and arena.ledger.committed == 0
        self.saved.append((game_id, document))
        if not self.after:
            self.entered.set()
            if self.release is not None:
                await self.release.wait()
        try:
            result = await self.actual_save(game_id, document)
        except (OSError, RefereeError) as error:
            self.failure = error
            raise
        if self.after:
            self.entered.set()
            await self.release.wait()
        return result

    def _registry_game(self, game_id):
        runtime = self.actual_game(game_id)
        if game_id.startswith("arena-") and not self.observers:
            self.observers.append(asyncio.create_task(self._read_pending(game_id)))
        return runtime

    async def _read_pending(self, game_id):
        game = self.bundle.arena.games[game_id]
        assert game.task.done() and self.bundle.arena.current is None
        assert self.bundle.controller.driver_task(game_id) is None
        response = await self.http.get(f"/api/arena/games/{game_id}/live")
        assert response.status_code == 404 and game.error is None

    def launch(self, game_id):
        """启动时必须已经有持久覆盖且仍未发布新 current。"""
        arena = self.bundle.arena
        assert arena.current == self.previous and arena.lock.locked()
        if arena.config.deal_animation_ms > 0:
            assert len(self.saved) == 1
            assert (arena.overrides / f"{game_id}.json").is_file()
        self.launched.append(game_id)
        return self.actual_launch(game_id)


@pytest.mark.parametrize("duration", [0, 1800, 5000])
async def test_first_live_has_persisted_window_without_read_accumulation(
    tmp_path, monkeypatch, duration
):
    fake = FakeDeepSeek(gate=_hold_model)
    bundle, _ = await arena_bundle(
        tmp_path, monkeypatch, fake=fake, changes={"deal_animation_ms": duration}
    )
    try:
        async with client(bundle) as http, _probe_context(bundle, monkeypatch) as probe:
            response = await http.post("/api/arena/games", json={"seed": 60})
            assert response.status_code == 201, response.text
            game_id = response.json()["active_game_id"]
            live = (await http.get(f"/api/arena/games/{game_id}/live")).json()
            _assert_window(bundle, probe, live, duration)
            facts = read_events(bundle.database.connection, game_id)
            stored = _stored_override(bundle, game_id)
            reread = (await http.get(f"/api/arena/games/{game_id}/live")).json()
            assert reread["timeline"] == live["timeline"]
            assert read_events(bundle.database.connection, game_id) == facts
            assert _stored_override(bundle, game_id) == stored
            assert probe.launched == [game_id]
            await _assert_old_game_untouched(http, bundle)
    finally:
        await bundle.close()


@asynccontextmanager
async def _probe_context(bundle, monkeypatch):
    with monkeypatch.context() as patcher:
        yield InitializationProbe(bundle, patcher)


def _assert_window(bundle, probe, live, duration):
    game_id = live["game_id"]
    assert bundle.arena.games[game_id].task is bundle.controller.driver_task(game_id)
    assert live["error"] is None
    timeline = live["timeline"]
    clips = {clip["id"]: clip for clip in timeline["clips"]}
    path = bundle.arena.overrides / f"{game_id}.json"
    if duration == 0:
        assert timeline["rev"] == 1 and not path.exists() and not probe.saved
        assert "e1:overlay" not in clips and "e1:pause:after" not in clips
        return
    assert timeline["rev"] == 2 and len(probe.saved) == 1
    document = probe.saved[0][1]
    assert document.model_dump(mode="json") == {
        "base_rev": 1,
        "edits": [
            {
                "op": "insert_pause",
                "event_seq": 1,
                "after": True,
                "duration_ms": duration,
            }
        ],
    }
    assert Overrides.model_validate_json(path.read_text()) == document
    overlay = clips["e1:overlay"]
    assert overlay["event_seq"] == 1 and overlay["start_ms"] == 0
    assert overlay["duration_ms"] == duration
    assert overlay["payload"]["status"] == "DEALT"
    assert overlay["payload"]["cards_left"] == {"0": 20, "1": 17, "2": 17}
    pause = clips["e1:pause:after"]
    assert pause["event_seq"] == 1 and pause["duration_ms"] == duration
    assert pause["start_ms"] == 0 and pause["track"] == "pause"
    assert clips["e2:overlay"]["start_ms"] == duration


async def _assert_old_game_untouched(http, bundle):
    old = await http.get(
        "/referee/games/game/timeline", headers={"Authorization": f"Bearer {REFEREE}"}
    )
    assert old.status_code == 200 and old.json()["rev"] == 1
    assert not (bundle.arena.overrides / "game.json").exists()


def _stored_override(bundle, game_id):
    paths = bundle.arena.overrides.glob(f"{game_id}.json")
    return next((path.read_bytes() for path in paths), None)


async def test_public_save_uses_revision_two_and_revision_one_conflicts(
    tmp_path, monkeypatch
):
    bundle, _ = await arena_bundle(
        tmp_path,
        monkeypatch,
        fake=FakeDeepSeek(gate=_hold_model),
        changes={"deal_animation_ms": 1800},
    )
    try:
        async with client(bundle) as http:
            created = await http.post("/api/arena/games", json={"seed": 60})
            game_id = created.json()["active_game_id"]
            path = bundle.arena.overrides / f"{game_id}.json"
            facts = read_events(bundle.database.connection, game_id)
            before = path.read_bytes()
            timeline = bundle.arena.timeline
            stored = Overrides.model_validate_json(before)
            with pytest.raises(RefereeError) as conflict:
                await timeline.save(game_id, stored)
            assert conflict.value.status == 409 and path.read_bytes() == before
            replacement = stored.model_copy(update={"base_rev": 2})
            assert await timeline.save(game_id, replacement) == {"rev": 3}
            live = (await http.get(f"/api/arena/games/{game_id}/live")).json()
            assert live["timeline"]["rev"] == 3
            assert read_events(bundle.database.connection, game_id) == facts
    finally:
        await bundle.close()


class PublicationFault:
    """仅对自有覆盖目录注入真实发布/恢复 IO 失败，不影响账本。"""

    def __init__(self, path, patcher, *, uncertain):
        """不触碰生产文件，保留原始与恢复异常对象供诊断断言。"""
        self.inode = path.stat().st_ino
        self.sync = os.fsync
        self.unlink = os.unlink
        self.original = OSError(errno.EIO, _FAULT_TEXT)
        self.recovery = PermissionError(errno.EACCES, _FAULT_TEXT)
        self.failed = False
        patcher.setattr(os, "fsync", self.fsync)
        if uncertain:
            patcher.setattr(os, "unlink", self.fail_unlink)

    def fsync(self, descriptor):
        """发布后首次目录同步失败；其余 IO 保持真实实现。"""
        if os.fstat(descriptor).st_ino == self.inode and not self.failed:
            self.failed = True
            raise self.original
        return self.sync(descriptor)

    def fail_unlink(self, target, **kwargs):
        """新局无旧覆盖；拒绝回滚删除以进入真正 Q021 隔离。"""
        if str(target).startswith("arena-") and str(target).endswith(".json"):
            raise self.recovery
        return self.unlink(target, **kwargs)


@pytest.mark.parametrize("failure", ["missing", "determinate", "uncertain"])
@pytest.mark.parametrize("prior_game", [False, True])
async def test_initialization_failure_is_503_without_launch_or_publication(
    tmp_path, monkeypatch, failure, *, prior_game
):
    fake = FakeDeepSeek()
    bundle, _ = await arena_bundle(
        tmp_path, monkeypatch, fake=fake, changes={"deal_animation_ms": 1800}
    )
    try:
        async with client(bundle) as http:
            previous = await _prior_game(bundle, http, prior_game=prior_game)
            timeline = bundle.arena.timeline
            with monkeypatch.context() as patcher:
                fault = _inject_failure(bundle, patcher, failure)
                probe = InitializationProbe(bundle, patcher)
                response = await http.post("/api/arena/games", json={"seed": 61})
                game_id = next(reversed(bundle.arena.ledger.data.games))
                _assert_failure(bundle, probe, response, game_id)
            _assert_failure_evidence(bundle, probe, fault, game_id, timeline)
            status = (await http.get("/api/arena/status")).json()
            assert status["active_game_id"] == previous
            assert status["status"] in ("idle", "finished")
            next_game = await http.post(
                "/api/arena/games", json={"players": BOT_PLAYERS}
            )
            assert next_game.status_code == 201
            assert next_game.json()["active_game_id"] != game_id
            assert not fake.requests
    finally:
        await bundle.close()


def _inject_failure(bundle, patcher, failure):
    if failure == "missing":
        patcher.setattr(bundle.arena, "timeline", None)
        return None
    return PublicationFault(
        bundle.arena.overrides, patcher, uncertain=failure == "uncertain"
    )


async def _prior_game(bundle, http, *, prior_game):
    if not prior_game:
        return None
    created = await http.post("/api/arena/games", json={"players": BOT_PLAYERS})
    assert created.status_code == 201
    game_id = created.json()["active_game_id"]
    await bundle.arena.games[game_id].task
    return game_id


def _assert_failure(bundle, probe, response, game_id):
    assert response.status_code == 503
    assert response.json() == {"detail": "Resource unavailable"}
    assert _FAULT_TEXT not in response.text and game_id not in bundle.arena.games
    assert not probe.launched and bundle.controller.driver_task(game_id) is None
    assert bundle.arena.ledger.reserved == 0 and bundle.arena.ledger.committed == 0
    assert bundle.arena.ledger.game(game_id)[:3] == (0, Decimal(0), Decimal(0))
    assert read_llm_calls(bundle.database.connection, game_id) == []
    _initial_facts(bundle, game_id)
    assert bundle.registry.game(game_id).engine.state.status == GameStatus.DEALT
    assert not bundle.arena.lock.locked()


def _assert_failure_evidence(bundle, probe, fault, game_id, timeline):
    path = bundle.arena.overrides / f"{game_id}.json"
    marker = bundle.arena.overrides / f"{game_id}.uncertain.json"
    if fault is None:
        assert not path.exists() and not marker.exists() and not probe.saved
        return
    error = probe.failure
    if isinstance(error, OverrideUncertainError):
        error = error.__cause__
        assert marker.is_file() and path.is_file()
        assert _FAULT_TEXT not in marker.read_text()
        assert isinstance(error, OverrideWriteError) and error.uncertain
        assert error.recovery == (fault.recovery,)
        with pytest.raises(OverrideUncertainError):
            timeline.check(game_id)
        with pytest.raises(OverrideUncertainError):
            RefereeTimeline(None, bundle.arena.overrides).check(game_id)
    else:
        assert not marker.exists() and not path.exists()
    assert isinstance(error, OverrideWriteError) and error.original is fault.original


@pytest.mark.parametrize("phase", ["before", "after"])
async def test_pending_initialization_is_hidden_and_cancellation_never_launches(
    tmp_path, monkeypatch, phase
):
    bundle, _ = await arena_bundle(
        tmp_path,
        monkeypatch,
        fake=FakeDeepSeek(),
        changes={"deal_animation_ms": 1800},
    )
    try:
        async with client(bundle) as http, _probe_context(bundle, monkeypatch) as probe:
            probe.release = asyncio.Event()
            probe.after = phase == "after"
            request = asyncio.create_task(http.post("/api/arena/games", json={}))
            await probe.entered.wait()
            status = (await http.get("/api/arena/status")).json()
            assert status["active_game_id"] is None and status["status"] == "idle"
            assert not request.done() and not probe.launched
            game_id = probe.saved[0][0]
            live = await http.get(f"/api/arena/games/{game_id}/live")
            assert live.status_code == 404
            with pytest.raises(RefereeError) as rejected:
                bundle.arena.status(game_id)
            game = bundle.arena.games[game_id]
            assert rejected.value.status == 404 and game.error is None
            request.cancel()
            with pytest.raises(asyncio.CancelledError):
                await request
            assert not bundle.arena.games and bundle.arena.current is None
            assert not bundle.arena.lock.locked()
            game_id = probe.saved[0][0]
            _initial_facts(bundle, game_id)
            assert bundle.controller.driver_task(game_id) is None
    finally:
        await bundle.close()


async def test_registry_reader_never_admits_initialization(tmp_path, monkeypatch):
    fake = FakeDeepSeek(gate=_hold_model)
    bundle, _ = await arena_bundle(
        tmp_path, monkeypatch, fake=fake, changes={"deal_animation_ms": 1800}
    )
    try:
        async with client(bundle) as http, _probe_context(bundle, monkeypatch) as probe:
            probe.http, probe.observers = http, []
            probe.actual_game = bundle.registry.game
            monkeypatch.setattr(bundle.registry, "game", probe._registry_game)
            created = await http.post("/api/arena/games", json={"seed": 60})
            await asyncio.gather(*probe.observers)
            assert created.status_code == 201
    finally:
        await bundle.close()


@pytest.mark.parametrize("value", [-1, True, False, 5001, "1800", 1.8])
def test_invalid_animation_is_rejected_statically(tmp_path, value):
    path = tmp_path / "not-created-ledger.json"
    with pytest.raises(ValidationError):
        ArenaConfig(ledger_path=path, deal_animation_ms=value)
    assert not path.exists()


def test_default_animation_is_zero(tmp_path):
    assert ArenaConfig(ledger_path=tmp_path / "unused.json").deal_animation_ms == 0
