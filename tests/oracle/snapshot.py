"""复核 Q-010 官方快照的清单、原文、本地副本和许可证完整性。"""

import hashlib
import json
from pathlib import Path

UPSTREAM_COMMIT = "718a5c920bf3361e34178a38f3b80458e176b351"
SOURCE_FILES = frozenset(
    f"douzero/env/{name}.py"
    for name in ("game", "move_generator", "move_detector", "move_selector", "utils")
)
INITIALIZERS = frozenset(("douzero/__init__.py", "douzero/env/__init__.py"))
LICENSE_SHA256 = "c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4"


def verify_snapshot(root: Path) -> None:
    """校验全部官方文件与空包入口；缺失、改动或多出源码时抛 ValueError。"""
    manifest = json.loads((root / "manifest.json").read_text())
    if manifest["commit"] != UPSTREAM_COMMIT or set(manifest["files"]) != SOURCE_FILES:
        raise ValueError("DouZero pinned commit or source inventory changed")
    expected = SOURCE_FILES | INITIALIZERS
    actual = {
        path.relative_to(root).as_posix() for path in (root / "douzero").rglob("*.py")
    }
    if actual != expected or set(manifest["package_initializers"]) != INITIALIZERS:
        raise ValueError("DouZero Python file inventory changed")
    for name, metadata in manifest["files"].items():
        _verify_source(root, name, metadata, manifest["header"])
    for name, digest in manifest["package_initializers"].items():
        _verify_digest(root / name, digest)
    _verify_digest(root / "LICENSE", LICENSE_SHA256)


def _verify_source(root: Path, name: str, metadata: dict, header: str) -> None:
    data = (root / name).read_bytes()
    encoded_header = header.encode()
    expected_url = (
        f"https://raw.githubusercontent.com/kwai/DouZero/{UPSTREAM_COMMIT}/{name}"
    )
    if not data.startswith(encoded_header) or metadata["url"] != expected_url:
        raise ValueError(f"DouZero source header or URL changed: {name}")
    if hashlib.sha256(data[len(encoded_header) :]).hexdigest() != metadata["sha256"]:
        raise ValueError(f"DouZero original bytes changed: {name}")
    _verify_digest(root / name, metadata["local_sha256"])


def _verify_digest(path: Path, expected: str) -> None:
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f"DouZero file missing or changed: {path.name}")
