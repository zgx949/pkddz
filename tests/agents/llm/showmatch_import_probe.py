"""新根/叶冷导入无可选SDK、业务写入、SQLite连接、dotenv或网络。"""

import importlib
import json
import os
import sys
from pathlib import Path

from tests.agents.llm.sdk_import_probe import MissingExtras


def audit(event, args):
    """只读源码导入允许，业务写、连接、进程和环境写一律拒绝。"""
    if event.startswith(
        ("socket.", "sqlite3.connect", "subprocess.", "os.putenv", "os.unsetenv")
    ):
        raise AssertionError(event)
    if event == "open":
        path, mode, flags = args
        assert not isinstance(mode, str) or not set(mode) & {"w", "a", "x", "+"}
        assert not flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND)
        if isinstance(path, str):
            assert Path(path).name != ".env"


def main():
    """进程只执行一种独立import顺序，保持cold真实性。"""
    assert not any(name.startswith("pkddz.") for name in sys.modules)
    before = dict(os.environ)
    sys.meta_path.insert(0, MissingExtras())
    sys.addaudithook(audit)
    order = sys.argv[1].split(",")
    for name in order:
        importlib.import_module("pkddz." + name)
    agents = importlib.import_module("pkddz.agents")
    show = importlib.import_module("pkddz.show")
    assert agents.SubmissionBinding("submit_action", "turn_id")
    assert show.ShowmatchTimeline and show.compile_showmatch_timeline
    assert "pkddz.agents.sdk" not in sys.modules
    assert dict(os.environ) == before
    sys.stdout.write(
        json.dumps(
            {
                "order": order,
                "executable": sys.executable,
                "base_prefix": sys.base_prefix,
                "paths": sys.path,
                "no_business_io": True,
            }
        )
    )


if __name__ == "__main__":
    main()
