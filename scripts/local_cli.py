"""Project-local foreground launcher, explicit preparation and stopped migration."""

import argparse
import fcntl
import os
import shutil
import socket
import sqlite3
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import typer
import yaml
from local_build import build, current_build, require_node
from local_config import check, new_configuration
from local_files import local_home, private_directory
from local_migrate import migrate

from pkddz.server.bootstrap.serve_config import ServeManifest

MAX_PORT = 65535


def arguments() -> argparse.Namespace:
    """Parse path-only inputs; there is deliberately no secret-value option."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("prepare", "build", "start"))
    parser.add_argument(
        "--check", action="store_true", help="read-only, no HTTP probes"
    )
    parser.add_argument("--port", type=int, help="local listen port override")
    parser.add_argument(
        "--new", action="store_true", help="explicitly create EMPTY history"
    )
    parser.add_argument(
        "--from-preview", type=Path, help="stopped source JSON manifest"
    )
    parser.add_argument("--source-stopped", action="store_true")
    parser.add_argument(
        "--referee-token-file", type=Path, help="preserve old referee identity"
    )
    parser.add_argument(
        "--providers-env", type=Path, help="private DeepSeek/Seed3 file"
    )
    parser.add_argument(
        "--gateway-env", type=Path, help="private 3-provider gateway file"
    )
    options = parser.parse_args()
    validate_options(parser, options)
    return options


def validate_options(
    parser: argparse.ArgumentParser, options: argparse.Namespace
) -> None:
    """Reject ambiguous initialization and flags ignored by another operation."""
    initialization = options.new or options.from_preview is not None
    extra = options.source_stopped or options.referee_token_file is not None
    providers = options.providers_env is not None or options.gateway_env is not None
    if (initialization or extra or providers) and options.command != "prepare":
        parser.error("initialization options are only valid with prepare")
    if options.new and options.from_preview:
        parser.error("choose --new OR --from-preview")
    if options.from_preview and not (
        options.source_stopped and options.referee_token_file
    ):
        parser.error(
            "migration requires --source-stopped and --referee-token-file PATH"
        )
    if extra and not options.from_preview:
        parser.error("source/token options require --from-preview")
    if providers and not options.new:
        parser.error(
            "provider path selection requires --new; migration preserves its source"
        )
    validate_operation_options(parser, options, initialization=initialization)


def validate_operation_options(
    parser: argparse.ArgumentParser,
    options: argparse.Namespace,
    *,
    initialization: bool,
) -> None:
    """Keep listen/check controls separate from source selection validation."""
    if options.check and initialization:
        parser.error("--check never initializes; omit initialization options")
    if options.port is not None and (options.command != "start" or options.check):
        parser.error("--port is only valid for actual start, not preparation/check")
    if options.port is not None and not 1 <= options.port <= MAX_PORT:
        parser.error("port must be between 1 and 65535")


@contextmanager
def operation_lock(home: Path) -> Iterator[None]:
    """Keep local build/preparation/start mutually exclusive, including after exec."""
    private_directory(home.parent)
    path = home.parent / (home.name + ".launcher.lock")
    with path.open("a+b") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("This local installation is already in use") from None
        inherit_lock = True
        os.set_inheritable(stream.fileno(), inherit_lock)
        yield


def initialize(home: Path, options: argparse.Namespace) -> None:
    """Publish only a fully built/validated fresh snapshot; refuse every overwrite."""
    if home.exists() or home.is_symlink():
        raise ValueError(
            "Local home already exists; initialization never overwrites history"
        )
    stage = Path(tempfile.mkdtemp(prefix=".pkddz-stage-", dir=home.parent))
    try:
        private_directory(stage / "credentials")
        private_directory(stage / "data")
        if options.from_preview is not None:
            migrate(stage, options.from_preview, options.referee_token_file)
        else:
            new_configuration(stage, options.providers_env, options.gateway_env)
        check(stage, resources=False)
        build(stage)
        check(stage)
        stage.rename(home)
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def listen_port(model: ServeManifest, override: int | None) -> int:
    """Reject an occupied port without contacting or killing its current owner."""
    port = model.port
    if override is not None:
        port = override
    family = socket.AF_INET
    if model.host == "::1":
        family = socket.AF_INET6
    with socket.socket(family) as listener:
        try:
            listener.bind((model.host, port))
        except OSError:
            raise ValueError(
                "Listen port unavailable; choose --port or stop its owner yourself"
            ) from None
    return port


def start(home: Path, options: argparse.Namespace) -> None:
    """Exec existing serve CLI in the foreground without --start-games."""
    model = check(home, resources=False)
    port = listen_port(model, options.port)
    build(home)
    check(home)
    typer.echo(f"Serving http://{model.host}:{port} (Ctrl+C stops this process).")
    typer.echo(
        "No games auto-start. Token: local credentials/referee.token (never logged)."
    )
    os.execv(  # noqa: S606 - exec installed interpreter with fixed module and path argv.
        sys.executable,
        [
            sys.executable,
            "-m",
            "pkddz.server.serve",
            str(home / "serve.json"),
            "--referee-token-file",
            str(home / "credentials/referee.token"),
            "--port",
            str(port),
        ],
    )


def run(options: argparse.Namespace) -> None:
    """Keep read-only validation separate from preparation and listening."""
    home = local_home()
    if options.check:
        check(home)
        require_node()
        if not current_build(home):
            raise ValueError("Frontend inputs changed: run ./scripts/build-local.sh")
        typer.echo(
            "Configuration/resources/build ready; no HTTP or upstream requests made."
        )
        return
    with operation_lock(home):
        if options.new or options.from_preview is not None:
            initialize(home, options)
        elif options.command == "start":
            start(home, options)
        else:
            check(home, resources=False)
            build(home)
            check(home)
        typer.echo(
            "Prepared. Start with ./scripts/start-local.sh; no game has been started."
        )


def main() -> None:
    """Report only safe guidance; schema errors must never echo credential input."""
    os.umask(0o077)
    try:
        run(arguments())
    except (OSError, ValueError, sqlite3.Error, yaml.YAMLError) as error:
        # These libraries can include configuration values in their exception text.
        message = (
            "Local operation failed; inspect paths/schema/permissions and dependencies."
        )
        if type(error) is ValueError:
            message = str(error)
        typer.echo(message, err=True)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
