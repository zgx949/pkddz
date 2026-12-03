import os
from decimal import Decimal

import pytest
from tests.server.arena_support import KEY, arena_bundle, client

from pkddz.server.arena.arena_config import ArenaConfig, read_credential


def test_known_model_defaults_and_precise_maximum_reservation(tmp_path):
    config = ArenaConfig(ledger_path=tmp_path / "ledger.json")
    assert config.model_id == "deepseek-flash"
    assert config.context_tokens == 1_000_000 and config.max_tokens == 2048
    assert config.input_price_per_m_usd == Decimal("0.30")
    assert config.output_price_per_m_usd == Decimal("1.20")
    assert config.game_cap_usd == Decimal("0.50")
    assert config.total_cap_usd == Decimal("2.00")


@pytest.mark.parametrize(
    "changes",
    [
        {"max_tokens": True},
        {"context_tokens": 0},
        {"max_tokens": -1},
        {"total_cap_usd": "10000.01"},
        {"game_cap_usd": "1000.01", "total_cap_usd": "10000"},
        {"total_cap_usd": "0.25"},
        {"input_price_per_m_usd": "NaN"},
        {"output_price_per_m_usd": "-1"},
        {"api_key_env": "not-a-valid-name"},
        {"model_id": "unknown-without-verified-prices"},
        {"unknown": KEY},
    ],
)
def test_invalid_manifest_never_opens_any_network_or_ledger(tmp_path, changes):
    with pytest.raises(ValueError):
        ArenaConfig.model_validate({"ledger_path": tmp_path / "ledger.json", **changes})
    assert not (tmp_path / "ledger.json").exists()


def test_custom_model_requires_explicit_trusted_resources(tmp_path):
    value = ArenaConfig(
        ledger_path=tmp_path / "ledger.json",
        model_id="fake-model",
        context_tokens=4096,
        input_price_per_m_usd=Decimal("1"),
        output_price_per_m_usd=Decimal("2"),
    )
    assert value.model_id == "fake-model"


def test_env_file_reads_only_selected_key_without_shell_execution(
    tmp_path, monkeypatch
):
    source = tmp_path / "synthetic.env"
    source.write_text(
        "UNRELATED=$(touch NEVER)\nPKDDZ_TEST_ARENA_FILE_KEY='" + KEY + "'\n"
    )
    source.chmod(0o600)
    config = ArenaConfig(
        env_file=source,
        api_key_env="PKDDZ_TEST_ARENA_FILE_KEY",
        ledger_path=tmp_path / "ledger.json",
    )
    monkeypatch.delenv(config.api_key_env, raising=False)
    assert read_credential(config) == KEY
    assert os.environ[config.api_key_env] == KEY
    assert not (tmp_path / "NEVER").exists()
    monkeypatch.delenv(config.api_key_env)


def test_missing_explicit_file_does_not_fall_back_to_ambient(tmp_path, monkeypatch):
    config = ArenaConfig(
        env_file=tmp_path / "absent.env",
        api_key_env="PKDDZ_TEST_ARENA_FILE_KEY",
        ledger_path=tmp_path / "ledger.json",
    )
    monkeypatch.setenv(config.api_key_env, KEY)
    assert read_credential(config) is None


@pytest.mark.parametrize("problem", ["duplicate", "symlink", "hardlink", "permissions"])
def test_unsafe_credential_files_fail_closed_without_echo(tmp_path, problem):
    source = tmp_path / "source.env"
    source.write_text("PKDDZ_TEST_FILE_KEY=" + KEY + "\n")
    source.chmod(0o600)
    target = source
    if problem == "duplicate":
        source.write_text(source.read_text() * 2)
    elif problem == "permissions":
        source.chmod(0o644)
    elif problem == "hardlink":
        os.link(source, tmp_path / "linked.env")
    else:
        target = tmp_path / "linked.env"
        target.symlink_to(source)
    config = ArenaConfig(
        env_file=target,
        api_key_env="PKDDZ_TEST_FILE_KEY",
        ledger_path=tmp_path / "ledger.json",
    )
    with pytest.raises((ValueError, OSError)) as caught:
        read_credential(config)
    assert KEY not in repr(caught.value)


async def test_explicit_disabled_does_not_read_credential_or_create_ledger(
    tmp_path, monkeypatch
):
    def forbidden(_config):
        raise AssertionError("disabled Arena cannot read any environment source")

    monkeypatch.setattr("pkddz.server.arena.arena_session.read_credential", forbidden)
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, changes={"enabled": False})
    try:
        async with client(bundle) as http:
            assert (await http.get("/api/arena/status")).status_code == 404
        assert bundle.arena is None and not (tmp_path / "arena-ledger.json").exists()
    finally:
        await bundle.close()
