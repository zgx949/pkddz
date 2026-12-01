"""Local launcher filesystem boundaries; never execute or echo credential input."""

import hashlib
import json
import os
import stat
from pathlib import Path

from pkddz.server.serve_config import ServeManifest

REPO = Path(__file__).resolve().parent.parent
DEFAULT_HOME = REPO / ".local" / "pkddz"
PRIVATE_DIRECTORY = 0o700
PRIVATE_FILE = 0o600


def local_home() -> Path:
    """Return the fixed default, or an explicit isolated test/installation home."""
    selected = os.environ.get("PKDDZ_LOCAL_DIR")
    if selected is None:
        return DEFAULT_HOME
    path = Path(selected).expanduser()
    if not path.is_absolute():
        raise ValueError("PKDDZ_LOCAL_DIR must be absolute")
    return path


def private_directory(path: Path) -> None:
    """Create a private directory; refuse existing links or broad permissions."""
    path.mkdir(parents=True, mode=PRIVATE_DIRECTORY, exist_ok=True)
    require_private_directory(path)


def require_private_directory(path: Path) -> None:
    """Check an existing private directory without creating or changing it."""
    metadata = path.lstat()
    if not stat.S_ISDIR(metadata.st_mode):
        raise ValueError("Local directory must not be a link")
    if stat.S_IMODE(metadata.st_mode) != PRIVATE_DIRECTORY:
        raise ValueError("Local directory must have permissions 0700")


def regular_file(path: Path) -> None:
    """Reject links and special files before reading or copying local input."""
    metadata = path.lstat()
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
        raise ValueError("Expected a regular single-link local file")


def credential_file(path: Path) -> None:
    """Validate a private credential file without printing its contents."""
    regular_file(path)
    if stat.S_IMODE(path.stat().st_mode) != PRIVATE_FILE:
        raise ValueError("Credential files must have permissions 0600")


def write_private(path: Path, content: str) -> None:
    """Exclusively create a private file, never overwrite an existing identity."""
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, PRIVATE_FILE)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        stream.write(content)


def write_document(path: Path, document: dict[str, object]) -> None:
    """Write a new manifest with paths and variable names, never inline secrets."""
    write_private(path, json.dumps(document, ensure_ascii=False, indent=2) + "\n")


def unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Reject duplicate JSON configuration keys rather than dropping input."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate configuration key")
        result[key] = value
    return result


def read_model(path: Path) -> ServeManifest:
    """Validate actual serve schema without opening resources or providers."""
    regular_file(path)
    if path.suffix.lower() != ".json":
        raise ValueError("Local initialization accepts JSON manifests only")
    document = json.loads(path.read_text(), object_pairs_hook=unique_pairs)
    return ServeManifest.model_validate(document, context={"base": path.parent})


def source_fingerprint() -> str:
    """Hash frontend inputs and dependency identity, independent of mtimes/cwd."""
    digest = hashlib.sha256()
    paths = sorted((REPO / "web").rglob("*"))
    for path in paths:
        if frontend_input(path):
            digest.update(str(path.relative_to(REPO)).encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


def frontend_input(path: Path) -> bool:
    """Exclude generated output, dependency trees and review evidence."""
    excluded = {"node_modules", "dist", "evidence", ".DS_Store"}
    parts = path.relative_to(REPO / "web").parts
    return path.is_file() and not excluded.intersection(parts)


def reject_temporary_paths(model: ServeManifest) -> None:
    """Normal persisted startup must not depend on a temporary preview tree."""
    document = model.model_dump(mode="json")
    reject_temporary_values(document)


def reject_temporary_values(value: object) -> None:
    """Visit normalized schema values; reject temporary absolute paths only."""
    if isinstance(value, dict):
        for item in value.values():
            reject_temporary_values(item)
    elif isinstance(value, list):
        for item in value:
            reject_temporary_values(item)
    elif isinstance(value, str) and temporary_path(Path(value)):
        raise ValueError("Persisted startup still references /tmp; migrate first")


def temporary_path(path: Path) -> bool:
    """Recognize both public and canonical macOS temporary directory prefixes."""
    parts = path.parts
    return parts[:2] == ("/", "tmp") or parts[:3] == ("/", "private", "tmp")
