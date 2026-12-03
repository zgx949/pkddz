"""冻结 credentials 表 CRUD 的专测，不增加字段、迁移或明文凭证。"""

import sqlite3
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from pkddz.store import StoreError
from pkddz.store.security import credentials

_HASH = "a" * 64
_EXPIRY = datetime(2026, 11, 28, 1, tzinfo=UTC)


def _record():
    return credentials.Credential(_HASH, "g", 1, _EXPIRY)


def test_credentials_crud_preserves_frozen_schema_and_transactions(database):
    schema = database.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall()
    version = database.execute("PRAGMA user_version").fetchone()[0]
    credentials.create_credential(database, _record())
    assert credentials.read_credential(database, _HASH) == _record()
    changed = _EXPIRY + timedelta(hours=1)
    credentials.update_expiry(database, _HASH, changed)
    assert credentials.read_credential(database, _HASH) == replace(
        _record(), expires_at=changed
    )
    credentials.delete_credential(database, _HASH)
    credentials.delete_credential(database, _HASH)
    assert credentials.read_credential(database, _HASH) is None
    assert (
        database.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall()
        == schema
    )
    assert database.execute("PRAGMA user_version").fetchone()[0] == version
    assert not database.in_transaction


@pytest.mark.parametrize(
    "changes",
    [
        {"token_hash": "plaintext"},
        {"token_hash": "A" * 64},
        {"seat": -1},
        {"seat": 3},
        {"seat": True},
        {"seat": 1.0},
        {"game_id": ""},
        {"expires_at": datetime(2026, 11, 28)},
    ],
)
def test_invalid_credential_record_is_static_and_never_persisted(database, changes):
    with pytest.raises(StoreError, match="Invalid credential"):
        credentials.create_credential(database, replace(_record(), **changes))
    assert not database.execute("SELECT * FROM credentials").fetchall()


def test_duplicate_or_unknown_game_rolls_back_without_credential_mutation(database):
    credentials.create_credential(database, _record())
    with pytest.raises(sqlite3.IntegrityError):
        credentials.create_credential(database, _record())
    with pytest.raises(sqlite3.IntegrityError):
        credentials.create_credential(
            database, replace(_record(), game_id="unknown", token_hash="b" * 64)
        )
    assert credentials.read_credential(database, _HASH) == _record()
    assert not database.in_transaction


def test_corrupt_expiry_fails_closed_and_does_not_echo_stored_value(database):
    credentials.create_credential(database, _record())
    with database:
        database.execute("UPDATE credentials SET expires_at = ?", ("synthetic-secret",))
    with pytest.raises(StoreError) as error:
        credentials.read_credential(database, _HASH)
    assert "synthetic-secret" not in str(error.value)
    assert error.value.__context__ is None


def test_unknown_expiry_update_does_not_insert(database):
    with pytest.raises(StoreError):
        credentials.update_expiry(database, _HASH, _EXPIRY)
    assert credentials.read_credential(database, _HASH) is None
