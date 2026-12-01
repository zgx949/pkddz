"""R1-R4 regressions use ordinary fixtures; no restricted review probes are replayed."""

import importlib
import json
import os
import shutil
import tempfile
from pathlib import Path

import pytest
from tests.test_local_startup import (
    REPO,
    command,
    migrate_command,
    prepare,
    preview,
)

pytest_plugins = ("tests.test_local_startup",)


@pytest.fixture
def launcher_modules(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "scripts"))
    return (
        importlib.import_module("local_files"),
        importlib.import_module("local_config"),
    )


def test_r1_unignored_repo_home_is_rejected_before_writes(
    installation, launcher_modules, monkeypatch
):
    files, _config = launcher_modules
    monkeypatch.setattr(files, "REPO", installation)
    target = installation / "ordinary parent/home"
    monkeypatch.setenv("PKDDZ_LOCAL_DIR", str(target))
    with pytest.raises(ValueError, match=r"inside.*\.local"):
        files.local_home()
    assert not target.parent.exists()


def test_r2_ordinary_custom_credential_check_does_not_change_environment(
    installation, launcher_modules, monkeypatch
):
    files, config = launcher_modules
    name = "ITEM97_REVIEW_SENTINEL"
    monkeypatch.delenv(name, raising=False)
    source = installation / "ordinary.env"
    source.write_text(name + "=ordinary-review-sentinel\n")
    source.chmod(0o600)
    model = files.read_model(installation / "config/local.example.json")
    arena = model.arena.model_copy(update={"env_file": source, "api_key_env": name})
    model = model.model_copy(update={"arena": arena})
    before = os.environ.copy()
    config.provider_check(model)
    unchanged = os.environ.copy() == before
    assert unchanged


def test_r3_temporary_parent_alias_is_recognized(installation, launcher_modules):
    files, _config = launcher_modules
    temporary_parent = Path("/private") / "tmp"
    with tempfile.TemporaryDirectory(
        prefix="item97-comment-", dir=temporary_parent
    ) as name:
        source = Path(name) / "providers.env"
        source.write_text("# ordinary comment only\n")
        source.chmod(0o600)
        alias = installation / "permanent-looking-alias"
        alias.symlink_to(source.parent, target_is_directory=True)
        assert files.temporary_path(alias / source.name)


def test_r4_manifest_cannot_select_a_different_existing_dist(
    installation, launcher_modules
):
    home = prepare(installation)
    other = installation / "old-dist"
    shutil.copytree(home / "web-dist", other)
    path = home / "serve.json"
    document = json.loads(path.read_text())
    document["web_dist"] = str(other)
    path.write_text(json.dumps(document))
    result = command(installation, "start-local.sh", "--check")
    assert result.returncode == 1
    assert "web_dist must resolve to" in result.stderr
    _files, config = launcher_modules
    with pytest.raises(ValueError, match="web_dist must resolve to"):
        config.check(home, resources=False)


@pytest.mark.parametrize(
    "name", ["PATH", "NODE_OPTIONS", "PYTHONPATH", "DYLD_INSERT_LIBRARIES"]
)
def test_r2_execution_control_names_are_rejected_statically(launcher_modules, name):
    _files, config = launcher_modules
    with pytest.raises(ValueError, match="execution environment"):
        config.validate_credential_variable(name)


def test_r1_normalized_parent_alias_cannot_select_unignored_repo_tree(
    installation, launcher_modules, monkeypatch
):
    files, _config = launcher_modules
    monkeypatch.setattr(files, "REPO", installation)
    target = installation / "ordinary parent"
    target.mkdir(mode=0o700)
    alias = installation / ".local-alias"
    alias.symlink_to(target, target_is_directory=True)
    monkeypatch.setenv("PKDDZ_LOCAL_DIR", str(alias / "home"))
    with pytest.raises(ValueError, match=r"inside.*\.local"):
        files.local_home()
    assert not (target / "home").exists()


def test_r1_ignored_subtree_and_external_home_remain_supported(
    installation, launcher_modules, monkeypatch
):
    files, _config = launcher_modules
    monkeypatch.setattr(files, "REPO", installation)
    for target in (
        installation / ".local/custom home",
        installation.parent / "outside home",
    ):
        monkeypatch.setenv("PKDDZ_LOCAL_DIR", str(target))
        assert files.local_home() == target.resolve()
        assert not target.exists()


def test_r3_migration_copies_temporary_parent_alias_before_source_cleanup(installation):
    source, connection = preview(installation)
    temporary_parent = Path("/private") / "tmp"
    with tempfile.TemporaryDirectory(
        prefix="item97-comment-", dir=temporary_parent
    ) as name:
        temporary = Path(name)
        ordinary = temporary / "providers.env"
        ordinary.write_text("# ordinary comment only\n")
        ordinary.chmod(0o600)
        alias = installation / "permanent-looking-alias"
        alias.symlink_to(temporary, target_is_directory=True)
        path = source / "serve.json"
        document = json.loads(path.read_text())
        document["arena"]["env_file"] = str(alias / ordinary.name)
        path.write_text(json.dumps(document))
        try:
            result = migrate_command(installation, source)
            assert result.returncode == 0, result.stderr
        finally:
            connection.close()
        shutil.rmtree(temporary)
        home = installation / ".local/pkddz"
        saved = json.loads((home / "serve.json").read_text())
        assert saved["arena"]["env_file"] == "credentials/providers.env"
        assert (
            home / "credentials/providers.env"
        ).read_text() == "# ordinary comment only\n"
        checked = command(installation, "start-local.sh", "--check")
        assert checked.returncode == 0, checked.stderr


def test_r3_final_validation_rejects_a_temporary_dist_parent_alias(
    installation, launcher_modules
):
    files, _config = launcher_modules
    temporary_parent = Path("/private") / "tmp"
    with tempfile.TemporaryDirectory(
        prefix="item97-comment-", dir=temporary_parent
    ) as name:
        alias = installation / "permanent-looking-alias"
        alias.symlink_to(name, target_is_directory=True)
        model = files.read_model(installation / "config/local.example.json")
        model = model.model_copy(update={"web_dist": alias / "dist"})
        with pytest.raises(ValueError, match="still references /tmp"):
            files.reject_temporary_paths(model)


def test_r2_seed3_custom_variable_check_does_not_change_environment(
    installation, launcher_modules, monkeypatch
):
    files, config = launcher_modules
    name = "ITEM97_TTS_SENTINEL"
    monkeypatch.delenv(name, raising=False)
    source = installation / "ordinary-speech.env"
    source.write_text(name + "=ordinary-review-sentinel\n")
    source.chmod(0o600)
    model = files.read_model(installation / "config/local.example.json")
    speech = config.TTSConfig.model_validate(
        {"mode": "volcengine_seed3", "env_file": source, "api_key_env": name}
    )
    before = os.environ.copy()
    config.speech_check(model.model_copy(update={"tts": speech}))
    unchanged = os.environ.copy() == before
    assert unchanged
