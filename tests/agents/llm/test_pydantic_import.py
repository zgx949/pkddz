import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize("mode", ["root", "target", "facade"])
def test_cold_optional_import_has_no_business_io(mode):
    root = Path(__file__).resolve().parents[2]
    environment = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    result = subprocess.run(  # noqa: S603 -- 固定解释器与仓内只读探针。
        [sys.executable, str(root / "agents" / "llm" / "sdk_import_probe.py"), mode],
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    if mode in {"root", "target"}:
        assert data["root_imported"] and data["optional_modules_loaded"] == 0
    else:
        assert data == {
            "http_client_constructions": 0,
            "network_attempts": 0,
            "file_writes": 0,
        }
