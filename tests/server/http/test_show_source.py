import asyncio
import sqlite3
from contextlib import closing

import pytest
from starlette.testclient import TestClient
from tests.server.director.referee_support import AUTH, event
from tests.server.http.show_media_support import (
    LocalProvider,
    append_fact,
    next_turn,
    override,
    played,
    presentations,
    raw_events,
    show_harness,
)

from pkddz.server import (
    Overrides,
    RefereeError,
    ShowTimelineSource,
    create_app,
    show_source,
)
from pkddz.server.director.referee_timeline import RefereeTimeline
from pkddz.tts import TTSError


async def test_readonly_engine_snapshot_and_closed_before_tts(tmp_path, monkeypatch):
    setup = show_harness(tmp_path)
    connections = []
    real_read = show_source.read_events

    def inspect_read(connection, game_id, *, from_seq):
        assert from_seq == 0
        assert connection.in_transaction
        assert connection.execute("PRAGMA query_only").fetchone()[0] == 1
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            connection.execute("UPDATE games SET status = 'PLAYING'")
        connections.append(connection)
        return real_read(connection, game_id, from_seq=from_seq)

    def verify_closed():
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            connections[-1].execute("SELECT 1")

    monkeypatch.setattr(show_source, "read_events", inspect_read)
    setup.provider.observe = verify_closed
    before = raw_events(setup.config.referee.database)
    timeline = await setup.source.read("g_test", None)
    assert timeline["rev"] == 1
    assert len(connections) == 1
    assert len(setup.provider.calls) == 1
    assert raw_events(setup.config.referee.database) == before


async def test_single_snapshot_across_read_game_and_events(tmp_path, monkeypatch):
    setup = show_harness(tmp_path)
    read_game = show_source.read_game

    def append_after_game(connection, game_id):
        record = read_game(connection, game_id)
        append_fact(
            setup.config.referee.database,
            event("TurnSuspended", {"turn_id": 2, "cause": "manual", "detail": ""}, 5),
        )
        return record

    monkeypatch.setattr(show_source, "read_game", append_after_game)
    first = await setup.source.read("g_test", None)
    assert max(clip["event_seq"] for clip in first["clips"]) == 4
    monkeypatch.setattr(show_source, "read_game", read_game)
    second = await setup.source.read("g_test", None)
    assert second["rev"] == first["rev"] == 1
    assert max(clip["event_seq"] for clip in second["clips"]) == 5


@pytest.mark.parametrize(
    "mode",
    [
        "missing",
        "race",
        "missing-game",
        "bad-schema",
        "bad-event",
        "bad-fold",
        "bad-store",
    ],
)
async def test_database_errors_are_safe_and_never_create_or_migrate(
    tmp_path, monkeypatch, mode
):
    setup = show_harness(tmp_path)
    path = setup.config.referee.database
    game_id = "g_test"
    status = 503
    if mode == "missing":
        path.unlink()
    if mode == "race":
        monkeypatch.setattr(
            show_source, "_require_database", lambda path: path.unlink()
        )
    if mode == "missing-game":
        game_id = "missing"
        status = 404
    if mode in ("bad-schema", "bad-event", "bad-fold", "bad-store"):
        corrupt_database(path, mode)
    with pytest.raises(RefereeError) as failure:
        await setup.source.read(game_id, None)
    assert failure.value.status == status
    assert "private-secret" not in str(failure.value)
    assert not setup.provider.calls
    assert not setup.registry.hashes
    if mode in ("missing", "race"):
        assert not path.exists()
    if mode == "bad-schema":
        with closing(sqlite3.connect(path)) as connection:
            assert connection.execute("PRAGMA user_version").fetchone()[0] == 0
            assert connection.execute("SELECT name FROM sqlite_master").fetchall() == []


def corrupt_database(path, mode):
    if mode == "bad-schema":
        path.unlink()
        sqlite3.connect(path).close()
        return
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("DROP TRIGGER events_no_update")
        changes = {
            "bad-event": "UPDATE events SET payload_json='{}' WHERE seq=3",
            "bad-fold": "UPDATE events SET game_clock_ms=1 WHERE seq=0",
            "bad-store": "UPDATE events SET payload_json='private-secret' WHERE seq=3",
        }
        connection.execute(changes[mode])
        connection.commit()


@pytest.mark.parametrize("config", ["empty", "missing", "wrong-agent"])
async def test_bad_seat_config_refused_before_tts(tmp_path, config):
    setup = show_harness(tmp_path)

    def seats(state):
        if config == "empty":
            return ()
        if config == "missing":
            raise KeyError("private-secret")
        original = presentations(state)
        return (original[0].model_copy(update={"agent_id": "wrong"}), *original[1:])

    source = ShowTimelineSource(
        setup.config.referee.database, seats, setup.provider, setup.registry
    )
    with pytest.raises(RefereeError) as failure:
        await source.read("g_test", None)
    assert failure.value.status == 503
    assert not setup.provider.calls
    assert not setup.registry.hashes


@pytest.mark.parametrize(
    "failure", [TTSError("private-secret"), asyncio.CancelledError()]
)
async def test_later_tts_failure_or_cancel_no_registration_and_no_publication(
    tmp_path, failure
):
    setup = show_harness(tmp_path)
    append_fact(setup.config.referee.database, played(5, 1))
    append_fact(setup.config.referee.database, next_turn(6, 2))
    setup.provider.failure = failure
    setup.provider.fail_text = "original-1"
    timeline = RefereeTimeline(setup.source, setup.config.local.overrides)
    before = raw_events(setup.config.referee.database)
    with pytest.raises((RefereeError, asyncio.CancelledError)) as caught:
        await timeline.save("g_test", Overrides.model_validate(override(1)))
    assert len(setup.provider.calls) == 2
    if isinstance(failure, asyncio.CancelledError):
        assert caught.value is failure
    else:
        assert caught.value.status == 503
    assert not setup.registry.hashes
    assert list(setup.config.local.audio.glob("*.wav"))
    assert not (setup.config.local.overrides / "g_test.json").exists()
    assert raw_events(setup.config.referee.database) == before


async def test_compile_target_failure_and_invalid_media_leave_no_whitelist(tmp_path):
    setup = show_harness(tmp_path)
    document = Overrides.model_validate(
        {"base_rev": 1, "edits": [{"op": "set_taunt", "event_seq": 2, "text": "wrong"}]}
    )
    with pytest.raises(RefereeError) as failure:
        await setup.source.read("g_test", document)
    assert failure.value.status == 503
    assert not setup.provider.calls
    append_fact(setup.config.referee.database, played(5, 1))
    synthesize = setup.provider.synthesize

    async def corrupt_later(text, voice):
        audio = await synthesize(text, voice)
        if text == "original-1":
            audio.envelope_path.write_text("[NaN]")
        return audio

    setup.provider.synthesize = corrupt_later
    with pytest.raises(RefereeError) as failure:
        await setup.source.read("g_test", None)
    assert failure.value.status == 503
    assert len(setup.provider.calls) == 2
    assert not setup.registry.hashes


def test_failed_http_override_does_not_publish_and_preserves_existing_media(tmp_path):
    setup = show_harness(tmp_path)
    with TestClient(create_app(setup.config), client=("127.0.0.1", 1)) as client:
        assert (
            client.get("/referee/games/g_test/timeline", headers=AUTH).status_code
            == 200
        )
        existing = setup.registry.hashes
        setup.provider.failure = TTSError("private-secret")
        setup.provider.fail_text = "fail-new"
        response = client.put(
            "/referee/games/g_test/overrides",
            headers=AUTH,
            json=override(1, "fail-new"),
        )
        assert response.status_code == 503
        assert response.json() == {"detail": "Resource unavailable"}
        assert setup.registry.hashes == existing
        assert not (setup.config.local.overrides / "g_test.json").exists()


async def test_optional_registry_and_invalid_id(tmp_path):
    setup = show_harness(tmp_path)
    source = ShowTimelineSource(
        setup.config.referee.database, presentations, setup.provider
    )
    assert (await source.read("g_test", None))["rev"] == 1
    assert not setup.registry.hashes
    with pytest.raises(RefereeError) as failure:
        await source.read("../private-secret", None)
    assert failure.value.status == 422


class BlockingProvider(LocalProvider):
    """真实 PCM 提供方，在指定编辑文本上提供确定性取消同步点。"""

    def __init__(self, directory):
        """显式创建本次测试使用的事件，不启动线程或服务。"""
        super().__init__(directory)
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def synthesize(self, text, voice_id):
        """仅挂起 pending 文本，其他文本仍写真实 PCM。"""
        if text == "pending":
            self.entered.set()
            await self.release.wait()
        return await super().synthesize(text, voice_id)


async def test_actual_task_cancellation_and_parallel_reads_do_not_cross_collect(
    tmp_path,
):
    setup = show_harness(tmp_path)
    provider = BlockingProvider(setup.config.local.audio)
    source = ShowTimelineSource(
        setup.config.referee.database, presentations, provider, setup.registry
    )
    referee = RefereeTimeline(source, setup.config.local.overrides)
    await source.read("g_test", None)
    previous = setup.registry.hashes
    task = asyncio.create_task(
        referee.save("g_test", Overrides.model_validate(override(1, "pending")))
    )
    await provider.entered.wait()
    # 同一 source 的另一 read 在挂起调用仍存活时独立编译和登记。
    successful = await source.read(
        "g_test", Overrides.model_validate(override(1, "parallel"))
    )
    assert successful["rev"] == 2
    committed = setup.registry.hashes
    assert len(committed - previous) == 1
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert setup.registry.hashes == committed
    assert not (setup.config.local.overrides / "g_test.json").exists()
