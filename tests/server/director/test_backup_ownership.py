import errno
import json
import os
import secrets
from dataclasses import replace

import pytest
from starlette.testclient import TestClient
from tests.server.director.referee_fault_support import raw_events
from tests.server.director.referee_support import (
    AUTH,
    SECRET,
    harness,
    override_document,
)

from pkddz.server.app import create_app
from pkddz.server.director.referee_models import RefereeAuth


@pytest.fixture
def setup(tmp_path):
    return harness(tmp_path)


def retain_backup(client, monkeypatch):
    real_replace, real_unlink = os.replace, os.unlink
    original, secondary = (
        OSError(errno.EIO, SECRET),
        PermissionError(errno.EACCES, SECRET),
    )

    def replace_file(source, target, **kwargs):
        if str(source).startswith(".override-") and str(source).endswith(".tmp"):
            raise original
        return real_replace(source, target, **kwargs)

    def unlink_file(target, **kwargs):
        if str(target).endswith(".bak"):
            raise secondary
        return real_unlink(target, **kwargs)

    with monkeypatch.context() as patcher:
        patcher.setattr(os, "replace", replace_file)
        patcher.setattr(os, "unlink", unlink_file)
        response = client.put(
            "/referee/games/g_test/overrides", json=override_document(2), headers=AUTH
        )
    assert response.status_code == 503
    assert response.json() == {"detail": "Resource unavailable"}


def initial_save(client):
    assert client.put(
        "/referee/games/g_test/overrides", json=override_document(), headers=AUTH
    ).json() == {"rev": 2}


def assert_old_readable(client):
    response = client.get("/referee/games/g_test/timeline", headers=AUTH)
    assert response.status_code == 200
    assert response.json()["rev"] == 2


def test_owned_residue_survives_new_app_resources_and_allows_later_save(
    setup, monkeypatch
):
    config = setup.config
    path = config.local.overrides / "g_test.json"
    rows = raw_events(config.referee.database)
    with TestClient(create_app(config)) as client:
        initial_save(client)
        before = path.stat().st_ino, path.read_bytes()
        retain_backup(client, monkeypatch)
        assert_old_readable(client)
        retain_backup(client, monkeypatch)
        assert_old_readable(client)
    assert (path.stat().st_ino, path.read_bytes()) == before
    assert path.stat().st_nlink == 3
    fresh = replace(config, local=replace(config.local, uncertain_games=set()))
    with TestClient(create_app(fresh)) as restarted:
        assert_old_readable(restarted)
        saved = restarted.put(
            "/referee/games/g_test/overrides", json=override_document(2), headers=AUTH
        )
        assert saved.json() == {"rev": 3}
    assert raw_events(config.referee.database) == rows
    assert not list(path.parent.glob("*.uncertain.json"))


@pytest.mark.parametrize(
    "kind", ["unknown-name", "fake-internal-name", "extra-link", "forged-proof"]
)
def test_unknown_and_forged_hard_links_do_not_gain_ownership(setup, monkeypatch, kind):
    path = setup.config.local.overrides / "g_test.json"
    with TestClient(create_app(setup.config)) as client:
        initial_save(client)
        if kind in {"extra-link", "forged-proof"}:
            retain_backup(client, monkeypatch)
        _add_unowned_link(path, kind)
        response = client.get("/referee/games/g_test/timeline", headers=AUTH)
    assert response.status_code == 503
    assert response.json() == {"detail": "Resource unavailable"}


def _add_unowned_link(path, kind):
    name = ".override-g_test-" + "f" * 32 + ".bak"
    if kind == "unknown-name":
        name = "external-link"
    alias = path.parent / name
    alias.hardlink_to(path)
    if kind == "forged-proof":
        proof = json.loads(next(path.parent.glob("*.owner.json")).read_bytes())
        proof["backup_name"] = alias.name
        (path.parent / (alias.name + ".owner.json")).write_text(json.dumps(proof))


@pytest.mark.parametrize(
    "kind",
    [
        "bad-mac",
        "different-inode",
        "different-directory",
        "content",
        "proof-symlink",
        "proof-hardlink",
        "missing-backup",
    ],
)
def test_ownership_binds_proof_directory_inode_and_content(
    setup, monkeypatch, kind, tmp_path
):
    path = setup.config.local.overrides / "g_test.json"
    with TestClient(create_app(setup.config)) as client:
        initial_save(client)
        retain_backup(client, monkeypatch)
    _damage_proof(path, kind, tmp_path)
    config = replace(
        setup.config, local=replace(setup.config.local, uncertain_games=set())
    )
    with TestClient(create_app(config)) as client:
        assert (
            client.get("/referee/games/g_test/timeline", headers=AUTH).status_code
            == 503
        )


def _damage_proof(path, kind, tmp_path):
    proof_path = next(path.parent.glob("*.owner.json"))
    proof = json.loads(proof_path.read_bytes())
    if kind in {"bad-mac", "different-inode", "different-directory"}:
        fields = {
            "bad-mac": "mac",
            "different-inode": "target_inode",
            "different-directory": "directory_inode",
        }
        field = fields[kind]
        proof[field] = str(proof[field]) + "bad"
        proof_path.write_text(json.dumps(proof))
        return
    _damage_link_or_content(path, proof_path, kind, tmp_path)


def _damage_link_or_content(path, proof_path, kind, tmp_path):
    if kind == "content":
        path.write_text(json.dumps(override_document(99)))
        return
    if kind == "missing-backup":
        next(path.parent.glob("*.bak")).unlink()
        (tmp_path / "outside-link").hardlink_to(path)
        return
    original = tmp_path / "proof-copy"
    proof_path.rename(original)
    if kind == "proof-symlink":
        proof_path.symlink_to(original)
        return
    proof_path.hardlink_to(original)


def test_wrong_authority_cannot_adopt_residue(setup, monkeypatch):
    with TestClient(create_app(setup.config)) as client:
        initial_save(client)
        retain_backup(client, monkeypatch)
    replacement = secrets.token_urlsafe(32)
    config = replace(setup.config, auth=RefereeAuth(replacement))
    with TestClient(create_app(config)) as client:
        response = client.get(
            "/referee/games/g_test/timeline",
            headers={"Authorization": "Bearer " + replacement},
        )
    assert response.status_code == 503


def test_valid_mac_cannot_be_replayed_in_another_directory(
    setup, monkeypatch, tmp_path
):
    original = setup.config.local.overrides
    with TestClient(create_app(setup.config)) as client:
        initial_save(client)
        retain_backup(client, monkeypatch)
    path, backup = original / "g_test.json", next(original.glob("*.bak"))
    proof = next(original.glob("*.owner.json"))
    other = tmp_path / "different-directory"
    other.mkdir()
    (other / path.name).hardlink_to(path)
    (other / backup.name).hardlink_to(path)
    (other / proof.name).write_bytes(proof.read_bytes())
    path.unlink()
    backup.unlink()
    assert (other / path.name).stat().st_nlink == 2
    config = replace(setup.config, local=replace(setup.config.local, overrides=other))
    with TestClient(create_app(config)) as client:
        assert (
            client.get("/referee/games/g_test/timeline", headers=AUTH).status_code
            == 503
        )


def test_valid_mac_does_not_authorize_new_inode_at_same_names(
    setup, monkeypatch, tmp_path
):
    path = setup.config.local.overrides / "g_test.json"
    with TestClient(create_app(setup.config)) as client:
        initial_save(client)
        retain_backup(client, monkeypatch)
    backup = next(path.parent.glob("*.bak"))
    replacement = tmp_path / "replacement"
    replacement.write_bytes(path.read_bytes())
    replacement.replace(path)
    backup.unlink()
    backup.hardlink_to(path)
    assert path.stat().st_nlink == 2
    with TestClient(create_app(setup.config)) as client:
        assert (
            client.get("/referee/games/g_test/timeline", headers=AUTH).status_code
            == 503
        )
