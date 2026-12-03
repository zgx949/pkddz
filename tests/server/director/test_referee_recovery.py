import errno
import os
import stat
from dataclasses import replace

import pytest
from starlette.testclient import TestClient
from tests.server.director.referee_fault_support import add_game, raw_events
from tests.server.director.referee_support import (
    AUTH,
    SECRET,
    harness,
    override_document,
)

from pkddz.server.app import create_app
from pkddz.server.director.referee_files import (
    OverrideWriteError,
    directory,
    override_lock,
    write_overrides,
)
from pkddz.server.director.referee_models import Overrides

UNCERTAIN = {"detail": "Override publication outcome uncertain"}


@pytest.fixture
def setup(tmp_path):
    return harness(tmp_path)


def directory_fault(real, errors):
    def fsync(descriptor):
        if stat.S_ISDIR(os.fstat(descriptor).st_mode):
            raise errors[0]
        return real(descriptor)

    return fsync


@pytest.mark.parametrize("existing", [False, True])
def test_directory_eio_restores_old_inode_or_absence(setup, monkeypatch, existing):
    path = setup.config.local.overrides / "g_test.json"
    before_events = raw_events(setup.config.referee.database)
    with TestClient(create_app(setup.config)) as client:
        revision = 1
        if existing:
            assert (
                client.put(
                    "/referee/games/g_test/overrides",
                    json=override_document(),
                    headers=AUTH,
                ).status_code
                == 200
            )
            revision = 2
        before = _visible(path)
        with monkeypatch.context() as patcher:
            fault = OSError(errno.EIO, SECRET)
            patcher.setattr(os, "fsync", directory_fault(os.fsync, [fault]))
            response = client.put(
                "/referee/games/g_test/overrides",
                json=override_document(revision),
                headers=AUTH,
            )
        assert response.status_code == 503
        assert response.json() == {"detail": "Resource unavailable"}
        assert _visible(path) == before
        assert (
            client.get("/referee/games/g_test/timeline", headers=AUTH).json()["rev"]
            == revision
        )
    assert raw_events(setup.config.referee.database) == before_events
    assert not list(path.parent.glob("*.uncertain.json"))
    assert not list(path.parent.glob("*.bak"))


def _visible(path):
    if not path.exists():
        return None
    return path.stat().st_ino, path.read_bytes()


def test_original_and_rollback_sync_faults_remain_diagnosable(setup, monkeypatch):
    fault = OSError(errno.EIO, SECRET)
    with (
        directory(setup.config.local.overrides) as descriptor,
        override_lock(descriptor, "g_test"),
    ):
        monkeypatch.setattr(os, "fsync", directory_fault(os.fsync, [fault]))
        with pytest.raises(OverrideWriteError) as failure:
            write_overrides(
                descriptor, "g_test", Overrides.model_validate(override_document())
            )
    assert failure.value.original is fault
    assert failure.value.__cause__ is fault
    assert failure.value.recovery == (fault,)
    assert failure.value.uncertain is False


def fail_recovery(monkeypatch, *, existing):
    real_sync = os.fsync
    first = [True]

    def fail_publish_sync(descriptor):
        if stat.S_ISDIR(os.fstat(descriptor).st_mode) and first[0]:
            first[0] = False
            raise OSError(errno.EIO, SECRET)
        return real_sync(descriptor)

    monkeypatch.setattr(os, "fsync", fail_publish_sync)
    _fail_restore_operation(monkeypatch, existing=existing)


def _fail_restore_operation(monkeypatch, *, existing):
    real_replace, real_unlink = os.replace, os.unlink

    def replace(source, target, **kwargs):
        if str(source).endswith(".bak"):
            raise PermissionError(errno.EACCES, SECRET)
        return real_replace(source, target, **kwargs)

    def unlink(target, **kwargs):
        if target == "g_test.json":
            raise OSError(errno.EIO, SECRET)
        return real_unlink(target, **kwargs)

    if existing:
        monkeypatch.setattr(os, "replace", replace)
    else:
        monkeypatch.setattr(os, "unlink", unlink)


@pytest.mark.parametrize("existing", [False, True])
def test_uncertain_isolates_only_timeline_and_overrides_and_survives_new_app(
    setup, monkeypatch, existing
):
    add_game(setup.config.referee.database, "other")
    before_events = raw_events(setup.config.referee.database)
    with TestClient(create_app(setup.config)) as client:
        revision = _initial_revision(client, existing=existing)
        with monkeypatch.context() as patcher:
            fail_recovery(patcher, existing=existing)
            response = client.put(
                "/referee/games/g_test/overrides",
                json=override_document(revision),
                headers=AUTH,
            )
        assert response.status_code == 503 and response.json() == UNCERTAIN
        _assert_isolated(client)
        assert (
            client.get("/referee/games/other/timeline", headers=AUTH).status_code == 200
        )
    marker = setup.config.local.overrides / "g_test.uncertain.json"
    assert marker.exists() and SECRET not in marker.read_text()
    assert bool(list(marker.parent.glob("*.bak"))) == existing
    fresh = replace(
        setup.config, local=replace(setup.config.local, uncertain_games=set())
    )
    with TestClient(create_app(fresh)) as restarted:
        _assert_isolated(restarted)
    assert raw_events(setup.config.referee.database) == before_events


def _initial_revision(client, *, existing):
    if existing:
        assert (
            client.put(
                "/referee/games/g_test/overrides",
                json=override_document(),
                headers=AUTH,
            ).status_code
            == 200
        )
        return 2
    return 1


def _assert_isolated(client):
    assert (
        client.get("/referee/games/g_test/timeline", headers=AUTH).json() == UNCERTAIN
    )
    assert (
        client.put(
            "/referee/games/g_test/overrides", json=override_document(99), headers=AUTH
        ).json()
        == UNCERTAIN
    )
    assert client.get("/referee/games/g_test", headers=AUTH).status_code == 200
    assert client.get("/referee/games/g_test/events", headers=AUTH).status_code == 200


def test_marker_write_failure_keeps_in_process_isolation(setup, monkeypatch):
    app = create_app(setup.config)
    real_open = os.open

    def fail_marker(name, *args, **kwargs):
        if str(name).startswith(".uncertain-"):
            raise OSError(errno.EIO, SECRET)
        return real_open(name, *args, **kwargs)

    with TestClient(app) as client:
        with monkeypatch.context() as patcher:
            fail_recovery(patcher, existing=False)
            patcher.setattr(os, "open", fail_marker)
            assert (
                client.put(
                    "/referee/games/g_test/overrides",
                    json=override_document(),
                    headers=AUTH,
                ).json()
                == UNCERTAIN
            )
        _assert_isolated(client)
    assert not (setup.config.local.overrides / "g_test.uncertain.json").exists()
    with TestClient(create_app(setup.config)) as rebuilt:
        _assert_isolated(rebuilt)


@pytest.mark.parametrize("shape", ["corrupt", "symlink", "directory", "unreadable"])
def test_bad_or_unreadable_marker_is_fail_closed(setup, tmp_path, monkeypatch, shape):
    marker = setup.config.local.overrides / "g_test.uncertain.json"
    _make_marker(marker, tmp_path, shape)
    real_stat = os.stat

    def fail_marker_stat(path, *args, **kwargs):
        if shape == "unreadable" and path == marker.name:
            raise PermissionError(errno.EACCES, SECRET)
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", fail_marker_stat)
    with TestClient(create_app(setup.config)) as client:
        _assert_isolated(client)


def _make_marker(marker, tmp_path, shape):
    if shape == "directory":
        marker.mkdir()
        return
    if shape == "symlink":
        marker.symlink_to(tmp_path / "missing")
        return
    marker.write_text("not-json")


def test_restore_verification_failure_is_uncertain_even_when_inode_was_moved_back(
    setup, monkeypatch
):
    real_stat = os.stat
    calls = [0]

    def cannot_verify(path, *args, **kwargs):
        if path == "g_test.json":
            calls[0] += 1
            if calls[0] == 2:
                raise OSError(errno.EIO, SECRET)
        return real_stat(path, *args, **kwargs)

    with TestClient(create_app(setup.config)) as client:
        _initial_revision(client, existing=True)
        before = _visible(setup.config.local.overrides / "g_test.json")
        with monkeypatch.context() as patcher:
            patcher.setattr(
                os, "fsync", directory_fault(os.fsync, [OSError(errno.EIO, SECRET)])
            )
            patcher.setattr(os, "stat", cannot_verify)
            assert (
                client.put(
                    "/referee/games/g_test/overrides",
                    json=override_document(2),
                    headers=AUTH,
                ).json()
                == UNCERTAIN
            )
        assert _visible(setup.config.local.overrides / "g_test.json") == before
        _assert_isolated(client)
