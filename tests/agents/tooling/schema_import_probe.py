"""在全新解释器审计 T18 导入和导出的文件、网络、进程、环境副作用。"""

import importlib
import json
import os
import sys

_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
_DENIED_EVENTS = {
    "os.system",
    "os.posix_spawn",
    "os.spawn",
    "os.fork",
    "os.mkdir",
    "os.remove",
    "os.rmdir",
    "os.rename",
    "os.chmod",
    "os.link",
    "os.symlink",
    "os.truncate",
    "os.utime",
    "os.putenv",
    "os.unsetenv",
}


def audit(event, arguments):
    if event in _DENIED_EVENTS or event.startswith(
        ("socket.", "sqlite3.", "subprocess.")
    ):
        raise RuntimeError(f"导出发生副作用: {event}")
    if event == "open":
        check_open(arguments)


def check_open(arguments):
    mode, flags = arguments[1:]
    if isinstance(mode, str) and set(mode) & {"w", "a", "x", "+"}:
        raise RuntimeError("导出试图写文件")
    if isinstance(flags, int) and flags & _WRITE_FLAGS:
        raise RuntimeError("导出试图写文件")


def check_export(channel):
    sys.dont_write_bytecode = True
    assert "pkddz.agents" not in sys.modules
    before = dict(os.environ)
    sys.addaudithook(audit)
    module = importlib.import_module("pkddz.agents.tooling.schema_export")
    for name in module.__all__:
        json.dumps(getattr(module, name)(), allow_nan=False)
    assert dict(os.environ) == before
    assert not {"openai", "anthropic", "google.genai", "mcp"} & sys.modules.keys()
    channel.send("ok")
    channel.close()
