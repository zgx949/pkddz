"""Role admission and private snapshot durability boundaries, without runtime IO."""

import json
from dataclasses import FrozenInstanceError

import pytest
from pydantic import TypeAdapter, ValidationError
from tests.server.roles.seat_roles_support import chosen_roles

from pkddz.agents.performance import personas
from pkddz.server.roles.seat_roles import Roles, SeatRole, resolve_snapshot
from pkddz.server.roles.seat_roles_store import DIRECTORY, read_snapshot, write_snapshot

DEFAULTS = ("Greedy Bot", "Random Bot", "Greedy Bot")


@pytest.mark.parametrize(
    "patch",
    [
        {"display_name": " "},
        {"display_name": "a" * 17},
        {"display_name": "<b>"},
        {"display_name": "hi\n"},
        {"display_name": "bad\u202e"},
        {"display_name": 2},
        {"custom_style": ""},
        {"custom_style": "a" * 241},
        {"custom_style": "<script>"},
        {"persona_id": "other"},
        {"voice_profile": "unapproved"},
        {"extra": "no"},
        {"persona_id": "neutral", "custom_style": "not allowed"},
    ],
)
def test_role_input_is_strict_plain_bounded_text(patch):
    raw = chosen_roles()[0].model_dump()
    with pytest.raises(ValidationError):
        SeatRole.model_validate({**raw, **patch})


def test_physical_triple_and_whitespace_unicode_validation():
    role = chosen_roles()[0].model_dump()
    assert (
        SeatRole.model_validate({**role, "display_name": "  甲  "}).display_name == "甲"
    )
    assert (
        SeatRole.model_validate({**role, "display_name": "😀" * 16}).display_name
        == "😀" * 16
    )
    for invalid in ([role], [role] * 4, {"0": role}, [None] * 3):
        with pytest.raises(ValidationError):
            TypeAdapter(Roles).validate_python(invalid)


def test_snapshot_exclusive_private_and_resolved_history(tmp_path, monkeypatch):
    database = tmp_path / "facts.sqlite"
    snapshot = resolve_snapshot("arena-fixture", chosen_roles(), DEFAULTS)
    assert read_snapshot(database, snapshot.game_id) is None
    write_snapshot(database, snapshot)
    path = tmp_path / DIRECTORY / (snapshot.game_id + ".json")
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o777 == 0o700
    with pytest.raises(FileExistsError):
        write_snapshot(database, snapshot)
    monkeypatch.setattr(personas, "PERSONAS", (personas.NEUTRAL,) * 3)
    restored = read_snapshot(database, snapshot.game_id)
    assert restored == snapshot
    assert restored.roles[2].resolved_persona.style != personas.NEUTRAL.style
    assert restored.roles[0].resolved_voice_id.endswith("uranus_bigtts")
    with pytest.raises(ValidationError):
        restored.customized = False
    with pytest.raises(FrozenInstanceError):
        restored.roles[0].resolved_persona.style = "changed"
    assert not list(path.parent.glob("*.tmp"))


@pytest.mark.parametrize(
    "damage", ["hash", "wrong-game", "bad-json", "extra", "profile-extra"]
)
def test_corrupt_or_wrong_game_never_falls_back(tmp_path, damage):
    database = tmp_path / "facts.sqlite"
    snapshot = resolve_snapshot("arena-fixture", chosen_roles(), DEFAULTS)
    write_snapshot(database, snapshot)
    path = tmp_path / DIRECTORY / "arena-fixture.json"
    raw = json.loads(path.read_text())
    if damage == "hash":
        raw["roles"][0]["display_name"] = "changed"
    elif damage == "wrong-game":
        path.rename(path.with_name("arena-other.json"))
        with pytest.raises(ValueError):
            read_snapshot(database, "arena-other")
        return
    elif damage == "extra":
        raw["unknown"] = "invalid"
    elif damage == "profile-extra":
        raw["roles"][0]["resolved_persona"]["unknown"] = "invalid"
    else:
        path.write_text("{broken")
        with pytest.raises(ValueError):
            read_snapshot(database, snapshot.game_id)
        return
    path.write_text(json.dumps(raw))
    with pytest.raises(ValueError):
        read_snapshot(database, snapshot.game_id)


@pytest.mark.parametrize("link", ["parent", "directory", "file", "permissions"])
def test_no_follow_and_private_permissions(tmp_path, link):
    real = tmp_path / "real"
    real.mkdir()
    database = real / "facts.sqlite"
    snapshot = resolve_snapshot("arena-fixture", chosen_roles(), DEFAULTS)
    write_snapshot(database, snapshot)
    if link == "parent":
        alias = tmp_path / "alias"
        alias.symlink_to(real, target_is_directory=True)
        database = alias / "facts.sqlite"
    elif link == "directory":
        directory = real / DIRECTORY
        directory.rename(real / "elsewhere")
        directory.symlink_to(real / "elsewhere", target_is_directory=True)
    elif link == "file":
        path = real / DIRECTORY / "arena-fixture.json"
        path.rename(path.with_name("source.json"))
        path.symlink_to(path.with_name("source.json"))
    else:
        (real / DIRECTORY).chmod(0o755)
    with pytest.raises((OSError, ValueError)):
        read_snapshot(database, snapshot.game_id)


def test_revision_identity_and_default_compatibility(tmp_path):
    default = resolve_snapshot("arena-default", None, DEFAULTS)
    custom = resolve_snapshot("arena-custom", chosen_roles(), DEFAULTS)
    other = resolve_snapshot("arena-other", chosen_roles(), DEFAULTS)
    assert default.revision() == 1
    assert custom.revision() != other.revision() != default.revision()
    assert default.roles[0].display_name == "Greedy Bot"
    assert default.roles[0].resolved_voice_id == ""
    with pytest.raises(ValueError):
        write_snapshot(
            tmp_path / "facts.sqlite",
            custom.model_copy(update={"game_id": "../escape"}),
        )
