"""在新解释器中审计 stats 根导入，不允许网络、子进程或文件写入。"""

import importlib
import os
import sys

_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
_DENIED_EVENTS = {
    "subprocess.Popen",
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
}


def audit(event, arguments):
    if event in _DENIED_EVENTS or event.startswith("socket."):
        raise RuntimeError(f"根导入发生副作用: {event}")
    if event == "open":
        check_open(arguments)


def check_open(arguments):
    mode, flags = arguments[1:]
    if isinstance(mode, str) and set(mode) & {"w", "a", "x", "+"}:
        raise RuntimeError("根导入试图写文件")
    if isinstance(flags, int) and flags & _WRITE_FLAGS:
        raise RuntimeError("根导入试图写文件")


def check_import(channel):
    sys.dont_write_bytecode = True
    assert "pkddz.stats" not in sys.modules
    sys.addaudithook(audit)
    module = importlib.import_module("pkddz.stats")
    assert len(module.__all__) == 16
    assert module.BootstrapConfig().resamples == 5000
    channel.send("ok")
    channel.close()
