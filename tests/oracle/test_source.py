"""验证第三方快照的固定来源和原始字节；不需要网络或可选训练包。"""

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from oracle.snapshot import INITIALIZERS, SOURCE_FILES, UPSTREAM_COMMIT, verify_snapshot

VENDOR = Path(__file__).parent / "vendor"
MANIFEST = json.loads((VENDOR / "manifest.json").read_text())
pytestmark = pytest.mark.oracle


@pytest.mark.parametrize("name", MANIFEST["files"], ids=str)
def test_official_source_is_unchanged(name):
    data = (VENDOR / name).read_bytes()
    header = MANIFEST["header"].encode()
    assert data.startswith(header)
    assert (
        hashlib.sha256(data[len(header) :]).hexdigest()
        == MANIFEST["files"][name]["sha256"]
    )
    assert UPSTREAM_COMMIT in MANIFEST["files"][name]["url"]


def test_pin_and_license():
    verify_snapshot(VENDOR)
    assert MANIFEST["commit"] == UPSTREAM_COMMIT
    assert MANIFEST["repository"] == "https://github.com/kwai/DouZero"
    assert MANIFEST["version"] == "1.1.0"
    assert MANIFEST["license"] == "Apache-2.0"
    data = (VENDOR / "LICENSE").read_bytes()
    assert hashlib.sha256(data).hexdigest() == MANIFEST["license_sha256"]
    assert b"Version 2.0, January 2004" in data


@pytest.mark.parametrize("name", sorted(SOURCE_FILES | INITIALIZERS | {"LICENSE"}))
@pytest.mark.parametrize("damage", ["missing", "changed"])
def test_missing_or_changed_snapshot_fails(tmp_path, name, damage):
    root = tmp_path / "vendor"
    shutil.copytree(VENDOR, root)
    path = root / name
    if damage == "missing":
        path.unlink()
    else:
        path.write_bytes(path.read_bytes() + b"\n# altered\n")
    with pytest.raises(ValueError, match="DouZero"):
        verify_snapshot(root)


def test_extra_code_inside_snapshot_fails(tmp_path):
    root = tmp_path / "vendor"
    shutil.copytree(VENDOR, root)
    (root / "douzero" / "extra.py").write_text('"""Unexpected code.。"""\n')
    with pytest.raises(ValueError, match="inventory"):
        verify_snapshot(root)
