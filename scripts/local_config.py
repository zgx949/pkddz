"""Create and check private serve inputs without opening provider clients."""

import json
import secrets
from pathlib import Path

import typer
from local_files import (
    REPO,
    credential_file,
    credential_text,
    private_directory,
    read_model,
    reject_temporary_paths,
    require_private_directory,
    write_document,
    write_private,
)

from pkddz.server.arena.arena_config import CredentialConfig
from pkddz.server.bootstrap.serve_config import ServeManifest, load_manifest
from pkddz.server.bootstrap.tts_config import TTSConfig
from pkddz.server.director.referee_models import RefereeAuth
from pkddz.server.providers.gateway_config import GatewayCredentials
from pkddz.tournament import open_track_database

EXECUTION_VARIABLES = {
    "PATH",
    "PATHEXT",
    "HOME",
    "USERPROFILE",
    "SHELL",
    "ENV",
    "BASH_ENV",
    "BASHOPTS",
    "SHELLOPTS",
    "CDPATH",
    "IFS",
    "ZDOTDIR",
    "COMSPEC",
    "SYSTEMROOT",
    "WINDIR",
    "APPDATA",
    "LOCALAPPDATA",
    "PWD",
    "OLDPWD",
    "TMP",
    "TEMP",
    "TMPDIR",
    "VIRTUAL_ENV",
    "PKDDZ_LOCAL_DIR",
    "LANG",
    "LANGUAGE",
}
EXECUTION_PREFIXES = (
    "PYTHON",
    "_PYTHON",
    "__PYVENV",
    "NODE_",
    "NPM_",
    "LD_",
    "DYLD_",
    "UV_",
    "GIT_",
    "LC_",
)
QUOTE_PAIR_LENGTH = 2


def validate_credential_variable(name: str) -> None:
    """Reserve interpreter, loader, shell and launcher controls at this boundary."""
    normalized = name.upper()
    if normalized in EXECUTION_VARIABLES or normalized.startswith(EXECUTION_PREFIXES):
        raise ValueError(
            "Credential variable selects execution environment; "
            "use a provider-specific name"
        )


def selected_credential(line: str, name: str) -> str | None:
    """Match the serve reader's literal dotenv syntax without executing input."""
    key, separator, value = line.strip().partition("=")
    if not separator or key.strip() != name:
        return None
    value = value.strip()
    if (
        len(value) >= QUOTE_PAIR_LENGTH
        and value[0] == value[-1]
        and value[0] in ("'", '"')
    ):
        value = value[1:-1]
    if not value or any(character.isspace() for character in value):
        raise ValueError("Invalid local credential")
    return value


def credential_present(config: CredentialConfig) -> bool:
    """Check only the selected private variable, never publish it to os.environ."""
    validate_credential_variable(config.api_key_env)
    if config.env_file is None:
        raise ValueError("Select an explicit private credential file")
    values = [
        selected_credential(line, config.api_key_env)
        for line in credential_text(config.env_file).splitlines()
    ]
    selected = [value for value in values if value is not None]
    if len(selected) > 1:
        raise ValueError("Duplicate local credential")
    return bool(selected)


def new_configuration(home: Path, providers: Path | None, gateway: Path | None) -> None:
    """Create an explicitly new empty installation; never open existing history."""
    document = json.loads((REPO / "config/local.example.json").read_text())
    write_private(home / "credentials/providers.env", "# DEEPSEEK_API_KEY\n")
    write_private(home / "credentials/gateway.env", "# SUB2API_BASE_URL\n")
    if providers is not None:
        credential_file(providers)
        document["arena"]["env_file"] = str(providers.absolute())
        select_speech(document, providers.absolute(), home)
    if gateway is not None:
        credential_file(gateway)
        document["arena"]["gateway"] = {"env_file": str(gateway.absolute())}
    write_document(home / "serve.json", document)
    write_private(home / "credentials/referee.token", secrets.token_urlsafe(32) + "\n")
    for name in ("audio", "overrides", "showmatch-journals"):
        private_directory(home / "data" / name)
    with open_track_database(home / "data/facts.sqlite"):
        pass


def select_speech(document: dict, providers: Path, home: Path) -> None:
    """Enable Seed3 only when the explicitly chosen private variable exists."""
    candidate = {"mode": "volcengine_seed3", "env_file": str(providers)}
    config = TTSConfig.model_validate(candidate, context={"base": home})
    if credential_present(config):
        document["tts"] = candidate


def provider_check(model: ServeManifest) -> None:
    """Read only selected variables; missing LLMs remain disabled by the server."""
    if model.arena is not None and model.arena.enabled:
        if model.arena.env_file is None:
            raise ValueError("Set arena.env_file to an explicit private 0600 file")
        credential_file(model.arena.env_file)
        deepseek = credential_present(model.arena)
        status = "disabled; set DEEPSEEK_API_KEY in arena.env_file"
        if deepseek:
            status = "configured (not probed)"
        typer.echo("DeepSeek: " + status)
        gateway = GatewayCredentials(model.arena.gateway)
        typer.echo("Gateway configured kinds (not probed): " + ", ".join(gateway.keys))
        if model.arena.gateway is None:
            typer.echo(
                "Gateway disabled; set arena.gateway.env_file for its 3 providers"
            )
    speech_check(model)


def speech_check(model: ServeManifest) -> None:
    """Cloud credential readiness never constructs or invokes the TTS provider."""
    if isinstance(model.tts, TTSConfig):
        if model.tts.env_file is None:
            raise ValueError("Set tts.env_file to an explicit private 0600 file")
        credential_file(model.tts.env_file)
        if not credential_present(model.tts):
            raise ValueError(
                "Seed3 missing: set VOLCENGINE_TTS_API_KEY in tts.env_file"
            )
        typer.echo("Seed3: configured (not probed)")
    else:
        typer.echo("Seed3 disabled; using explicit local TTS/recordings configuration")


def check(home: Path, *, resources: bool = True) -> ServeManifest:
    """Check schema, private credentials and optional resources without requests."""
    if not (home / "serve.json").is_file():
        raise ValueError("Not prepared: use prepare-local.sh --new OR --from-preview")
    require_private_directory(home)
    require_private_directory(home / "credentials")
    credential_file(home / "credentials/referee.token")
    RefereeAuth((home / "credentials/referee.token").read_text().strip())
    model = read_model(home / "serve.json")
    if model.web_dist.resolve() != (home / "web-dist").resolve():
        raise ValueError("web_dist must resolve to this installation's home/web-dist")
    reject_temporary_paths(model)
    provider_check(model)
    if resources:
        model = load_manifest(home / "serve.json")
    return model
