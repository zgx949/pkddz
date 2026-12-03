"""Private file permissions, selected-key isolation and explicit configuration."""

import os

import pytest
from pydantic import ValidationError
from tests.agents.llm.gateway_support import KEY
from tests.server.providers.gateway_support import private_gateway

from pkddz.server.providers.gateway_config import (
    GatewayConfig,
    GatewayCredentials,
    read_variable,
)


def test_configuration_never_accepts_plaintext_key_or_exposes_secret(tmp_path):
    path = private_gateway(tmp_path)
    config = GatewayConfig(env_file=path)
    keys = GatewayCredentials(config)
    assert set(keys.keys) == {"openai", "claude", "gemini"}
    assert KEY not in repr(config) + repr(keys) + repr(keys.keys)
    with pytest.raises(ValidationError):
        GatewayConfig(env_file=path, api_key=KEY)


@pytest.mark.parametrize("mode", [0o644, 0o400, 0o666])
def test_reject_nonprivate_file_without_echo(tmp_path, mode):
    path = private_gateway(tmp_path)
    path.chmod(mode)
    with pytest.raises(ValueError) as error:
        GatewayCredentials(GatewayConfig(env_file=path))
    assert KEY not in str(error.value)


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "directory", "parent"])
def test_reject_untrusted_file_identity(tmp_path, kind):
    path = private_gateway(tmp_path)
    target = path.parent / "selected"
    if kind == "symlink":
        target.symlink_to(path)
    elif kind == "hardlink":
        os.link(path, target)
    elif kind == "directory":
        target.mkdir(mode=0o700)
    else:
        path.parent.chmod(0o755)
        target = path
    with pytest.raises(ValueError):
        read_variable(target, "SUB2API_CODEX_API_KEY")


def test_missing_selected_key_is_unconfigured_without_ambient_fallback(
    tmp_path, monkeypatch
):
    path = private_gateway(tmp_path)
    path.write_text("SUB2API_BASE_URL=https://gateway.example\n")
    monkeypatch.setenv("SUB2API_CODEX_API_KEY", "synthetic-ambient-forbidden")
    keys = GatewayCredentials(GatewayConfig(env_file=path))
    assert keys.keys == {} and GatewayCredentials(None).keys == {}


@pytest.mark.parametrize(
    "origin",
    [
        "http://public.example",
        "https://gateway.example/x",
        "https://gateway.example#fragment",
    ],
)
def test_wrong_origin_cannot_bind_a_key(tmp_path, origin):
    path = private_gateway(tmp_path)
    path.write_text("SUB2API_BASE_URL=" + origin + "\nSUB2API_CODEX_API_KEY=" + KEY)
    with pytest.raises(ValueError, match="origin"):
        GatewayCredentials(GatewayConfig(env_file=path))
