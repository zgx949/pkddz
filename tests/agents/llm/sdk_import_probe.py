"""独立解释器检查可选入口；只在子进程阻断构造、连接与文件写入。"""

import importlib.abc
import json
import os
import socket
import sys
from contextlib import ExitStack
from unittest import mock

BLOCKED = (
    "openai",
    "anthropic",
    "google",
    "httpx2",
    "httpx",
    "pydantic_ai",
    "mcp",
    "mcp_types",
    "fastapi",
    "starlette",
    "uvicorn",
    "aiosqlite",
)


def _blocked(fullname):
    return (
        fullname.split(".")[0] in BLOCKED
        or fullname == "pkddz.server"
        or fullname.startswith("pkddz.server.")
    )


class MissingExtras(importlib.abc.MetaPathFinder):
    """阻断所有SDK、HTTP和server extras，不以已缓存模块冒充冷导入。"""

    def find_spec(self, fullname, _path=None, _target=None):
        """公开finder参数只用于本次子进程缺依赖模拟。"""
        if _blocked(fullname):
            raise ImportError("optional dependency intentionally blocked")


def check_root():
    sys.meta_path.insert(0, MissingExtras())
    agents = importlib.import_module("pkddz.agents")
    assert agents.BaseAgent and agents.PlayerToolBoundary and agents.export_openai_tools
    assert not any(_blocked(name) for name in sys.modules)
    assert "pkddz.agents.sdk" not in sys.modules
    assert "pkddz.agents.mcp_server" not in sys.modules
    return {"root_imported": True, "optional_modules_loaded": 0}


def check_target():
    sys.meta_path.insert(0, MissingExtras())
    target = importlib.import_module("pkddz.agents.llm.provider_target")
    assert target.provider_url
    return check_root()


def check_facade():
    http = importlib.import_module("httpx2")
    counts = {"http_client_constructions": 0, "network_attempts": 0, "file_writes": 0}

    def client(*_args, **_kwargs):
        counts["http_client_constructions"] += 1
        raise AssertionError("facade import constructed an HTTP client")

    def network(*_args, **_kwargs):
        counts["network_attempts"] += 1
        raise AssertionError("facade import attempted network IO")

    def audit(event, args):
        if event == "open" and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT):
            counts["file_writes"] += 1
            raise AssertionError("facade import attempted a file write")

    with ExitStack() as stack:
        stack.enter_context(mock.patch.object(http.Client, "__init__", client))
        stack.enter_context(mock.patch.object(http.AsyncClient, "__init__", client))
        stack.enter_context(mock.patch.object(socket.socket, "connect", network))
        stack.enter_context(mock.patch.object(socket.socket, "connect_ex", network))
        stack.enter_context(mock.patch.object(socket, "getaddrinfo", network))
        sys.addaudithook(audit)
        sdk = importlib.import_module("pkddz.agents.sdk")
        assert len(sdk.__all__) == 7
    return counts


def main():
    """按显式子进程模式调用，避免规则禁止的三目表达式。"""
    probe = {"root": check_root, "target": check_target, "facade": check_facade}[
        sys.argv[1]
    ]
    sys.stdout.write(json.dumps(probe()) + "\n")


if __name__ == "__main__":
    main()
