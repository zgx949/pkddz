"""Build persistent same-origin assets only when tracked inputs change."""

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import typer
from local_files import REPO, source_fingerprint


def require_node() -> None:
    """Give explicit first-install instructions without installing or probing."""
    if shutil.which("node") is None or shutil.which("npm") is None:
        raise ValueError("Install Node ^20.19 / ^22.12 / >=24 and npm, then npm ci")
    if not (REPO / "web/node_modules/.package-lock.json").is_file():
        raise ValueError("Missing frontend dependencies: (cd web && npm ci)")
    installed = json.loads((REPO / "web/node_modules/.package-lock.json").read_text())
    locked = json.loads((REPO / "web/package-lock.json").read_text())
    for name, package in installed["packages"].items():
        if package.get("version") != locked["packages"].get(name, {}).get("version"):
            raise ValueError("Frontend dependency versions changed: (cd web && npm ci)")
    required = locked["packages"].get("", {}).get("dependencies", {})
    if any("node_modules/" + name not in installed["packages"] for name in required):
        raise ValueError("Frontend dependencies missing: (cd web && npm ci)")


def build(home: Path, *, force: bool = False) -> None:
    """Run local typecheck/Vite; npm never installs packages in this path."""
    require_node()
    stamp = home / "frontend.sha256"
    expected = source_fingerprint()
    if not force and current_build(home):
        return
    stamp.unlink(missing_ok=True)
    typer.echo("Building frontend from current sources (no dependency install)...")
    result = subprocess.run(  # noqa: S603 - fixed npm build argv, no shell or secrets.
        [
            str(shutil.which("npm")),
            "run",
            "build",
            "--",
            "--outDir",
            str(home / "web-dist"),
            "--emptyOutDir",
        ],
        cwd=REPO / "web",
        check=False,
    )
    if result.returncode:
        raise ValueError("Frontend build failed; check Node/dependencies above")
    stamp.write_text(
        json.dumps({"source": expected, "output": artifact_fingerprint(home)})
    )


def current_build(home: Path) -> bool:
    """A successful build stamp and essential files are all required."""
    stamp = home / "frontend.sha256"
    if not stamp.is_file() or not (home / "web-dist/index.html").is_file():
        return False
    try:
        identity = json.loads(stamp.read_text())
    except ValueError:
        return False
    return identity == {
        "source": source_fingerprint(),
        "output": artifact_fingerprint(home),
    }


def artifact_fingerprint(home: Path) -> str:
    """Detect missing/modified built assets as well as changed source inputs."""
    digest = hashlib.sha256()
    for path in sorted((home / "web-dist").rglob("*")):
        if path.is_file():
            digest.update(str(path.relative_to(home)).encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()
