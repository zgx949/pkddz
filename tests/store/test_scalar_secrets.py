"""显式注入的随机合成秘密不能通过 SQL 标量进入数据库或 WAL。"""

import sqlite3
from uuid import uuid4

import pytest
from pydantic import TypeAdapter
from store_fixtures import call, event, game, initial_events, tool_event

from pkddz.engine import Event, fold
from pkddz.store import (
    ActionRequest,
    GameCache,
    GameRecord,
    LlmCall,
    StoreError,
    append_events,
    append_llm_call,
    create_game,
    read_action_request,
    read_events,
    read_game,
    read_llm_calls,
    transaction,
    update_game_cache,
)

EVENTS = TypeAdapter(Event)


def _rejected(request_id):
    return event(
        "ActionRejected",
        seq=3,
        payload={
            "turn_id": 1,
            "seat": 0,
            "request_id": request_id,
            "raw": "PASS",
            "reason_code": "MUST_PLAY",
            "message": "首出不能 PASS",
            "attempts_left": 1,
        },
    )


def _assert_secret_absent_from_files(tmp_path, credential):
    contains_in_wal = (
        credential.encode() in (tmp_path / "store.sqlite-wal").read_bytes()
    )
    contains_in_main = credential.encode() in (tmp_path / "store.sqlite").read_bytes()
    assert not contains_in_wal
    assert not contains_in_main


@pytest.mark.parametrize("suffix", ["", "-client-request"])
def test_secret_request_key_is_atomically_rejected_without_plaintext(
    database,
    tmp_path,
    suffix,
):
    credential = "synthetic-" + uuid4().hex
    request_id = credential + suffix
    prefix = initial_events()
    rejected = _rejected(request_id)
    assert (
        fold([EVENTS.validate_python(raw) for raw in [*prefix, rejected]]).status
        == "PLAYING"
    )
    append_events(database, "g", prefix)
    with pytest.raises(StoreError, match="显式密钥") as caught, transaction(database):
        update_game_cache(database, "g", GameCache(status="PLAYING"))
        append_llm_call(database, call())
        append_events(
            database,
            "g",
            [rejected],
            request=ActionRequest(request_id=request_id, response={"ok": False}),
            secrets=(credential,),
        )
    contains_in_error = credential in str(caught.value)
    assert not contains_in_error
    assert read_events(database, "g") == prefix
    assert read_action_request(database, "g", request_id) is None
    assert read_game(database, "g").status == "CREATED"
    assert read_llm_calls(database, "g") == []
    _assert_secret_absent_from_files(tmp_path, credential)
    database.close()
    contains_after_close = (
        credential.encode() in (tmp_path / "store.sqlite").read_bytes()
    )
    assert not contains_after_close


def test_rejected_secret_key_does_not_coalesce_normal_idempotency_keys(database):
    credential = "synthetic-" + uuid4().hex
    append_events(database, "g", initial_events())
    with pytest.raises(StoreError, match="显式密钥"):
        append_events(
            database,
            "g",
            [_rejected(credential)],
            request=ActionRequest(request_id=credential, response={}),
            secrets=(credential,),
        )
    first = ActionRequest(request_id="normal-first", response={"original": 1})
    append_events(
        database,
        "g",
        [_rejected(first.request_id)],
        request=first,
        secrets=(credential,),
    )
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        append_events(
            database, "g", [tool_event(seq=4)], request=first, secrets=(credential,)
        )
    second = ActionRequest(request_id="normal-second", response={"original": 2})
    append_events(
        database, "g", [tool_event(seq=4)], request=second, secrets=(credential,)
    )
    assert read_action_request(database, "g", first.request_id) == {"original": 1}
    assert read_action_request(database, "g", second.request_id) == {"original": 2}
    assert len(read_events(database, "g")) == 5


def _create_private_scalar(database, field, credential):
    raw = game("new").model_dump()
    raw[field] = credential
    if field == "seat_map":
        raw[field] = {"0": credential, "1": "b", "2": "c"}
    create_game(database, GameRecord.model_validate(raw), secrets=(credential,))


def _cache_private_scalar(database, field, credential):
    raw = GameCache(status="PLAYING").model_dump()
    raw[field] = credential
    update_game_cache(
        database, "g", GameCache.model_validate(raw), secrets=(credential,)
    )


def _call_private_scalar(database, field, credential):
    raw = call().model_dump()
    raw[field] = credential
    append_llm_call(database, LlmCall.model_validate(raw), secrets=(credential,))


@pytest.mark.parametrize(
    ("writer", "field"),
    [
        (_create_private_scalar, "id"),
        (_create_private_scalar, "track_id"),
        (_create_private_scalar, "deal_id"),
        (_create_private_scalar, "seat_map"),
        (_create_private_scalar, "started_at"),
        (_create_private_scalar, "finished_at"),
        (_cache_private_scalar, "started_at"),
        (_cache_private_scalar, "finished_at"),
        (_call_private_scalar, "game_id"),
        (_call_private_scalar, "agent_id"),
    ],
)
def test_other_scalar_write_boundaries_reject_injected_secret(
    database,
    tmp_path,
    writer,
    field,
):
    credential = "synthetic-" + uuid4().hex
    with pytest.raises(StoreError, match="显式密钥"):
        writer(database, field, credential)
    assert read_game(database, "g") == game()
    assert read_game(database, "new") is None
    assert read_events(database, "g") == []
    assert read_llm_calls(database, "g") == []
    _assert_secret_absent_from_files(tmp_path, credential)


def test_private_game_id_is_rejected_before_lookup_can_echo_it(database, tmp_path):
    credential = "synthetic-" + uuid4().hex
    with pytest.raises(StoreError, match="显式密钥") as caught:
        append_events(database, credential, [], secrets=(credential,))
    contains_in_error = credential in str(caught.value)
    assert not contains_in_error
    _assert_secret_absent_from_files(tmp_path, credential)
