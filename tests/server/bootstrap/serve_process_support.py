"""C 实际 CLI 子进程与只观察公开关闭边界的 Python profiler。"""

import asyncio
import json
import os
import signal
import socket
import sys
from pathlib import Path

from tests.server.bootstrap.serve_support import (
    REFEREE,
    fixture_manifest,
    write_manifest,
)

PROFILE = '''
import asyncio, dis, json, os, sqlite3, subprocess, sys
from pathlib import Path
if os.environ.get("C_SERVE_TRACE"):
    owned = {}
    def emit(event, **facts):
        facts.update(event=event, pid=os.getpid())
        try:
            facts["task"] = id(asyncio.current_task())
        except RuntimeError:
            facts["task"] = None
        os.write(1, ("C_TRACE " + json.dumps(facts) + "\\n").encode())
    def lease():
        environment = os.environ.copy()
        environment.pop("C_SERVE_TRACE", None)
        result = subprocess.run([sys.executable, "-c", LEASE, owned["path"]],
            env=environment, capture_output=True, text=True, check=True)
        return result.stdout.strip()
    LEASE = """
import sys
from pathlib import Path
from pkddz.tournament import ConfigError, open_existing_track_database, runner_lease
try:
    with open_existing_track_database(Path(sys.argv[1])) as database:
        with runner_lease(database):
            print('acquired')
except ConfigError:
    print('blocked')
"""
    def profile(frame, event, value):
        filename = frame.f_code.co_filename
        name = frame.f_code.co_name
        instance = frame.f_locals.get("self")
        if event == "return" and filename.endswith("/runtime_registry.py"):
            if name == "__init__" and type(instance).__name__ == "RuntimeRegistry":
                owned.update(connection=instance.database.connection,
                    path=str(instance.database.path))
                emit("registry_open", connection=id(owned["connection"]), lease=lease())
            if name == "close" and owned and not owned.get("released"):
                try:
                    owned["connection"].execute("SELECT 1")
                except sqlite3.ProgrammingError:
                    owned["released"] = True
                    emit("registry_closed_alive", connection=id(owned["connection"]),
                        lease=lease())
        if event == "c_return" and owned:
            if getattr(value, "__self__", None) is owned["connection"]:
                if value.__name__ == "close":
                    emit("database_closed", connection=id(owned["connection"]))
        if event == "return" and filename.endswith("/serve_lifespan.py"):
            if name == "begin_shutdown":
                emit("gate_closed", count=instance.in_flight)
            if name == "__call__" and value is not None:
                scope = frame.f_locals["scope"]
                emit("request_wait", path=scope.get("path"), count=instance.in_flight)
            if name == "wait_drained" and type(value) is bool:
                facts = dict(drained=value, count=instance.in_flight)
                if not value and owned:
                    row = owned["connection"].execute("SELECT 1").fetchone()
                    facts.update(sql_open=row[0],
                        lease=lease())
                emit("drained", **facts)
            if name == "_run_mcp":
                opcode = dis.opname[frame.f_code.co_code[frame.f_lasti]]
                if opcode.startswith("RETURN"):
                    emit("mcp_exited")
    sys.setprofile(profile)
'''


class CliProcess:
    """只拥有本测试创建的短命服务、管道与输出，不探测其它服务。"""

    def __init__(self, root):
        """记录明确测试目录并创建就绪与日志事件。"""
        self.root = root
        self.process = None
        self.stdout = []
        self.stderr = []
        self.events = []
        self.changed = asyncio.Event()
        self.ready = asyncio.Event()
        self.readers = []

    async def start(self, *, source="file", timeout=5.0, dist=None, driver_mode=None):
        """创建合成已有库，经安装的 pkddz 入口和 execv 真实启动。"""
        path, document = fixture_manifest(self.root)
        document["shutdown_drain_timeout_s"] = timeout
        if dist is not None:
            document["web_dist"] = str(dist)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            self.port = listener.getsockname()[1]
        write_manifest(path, document)
        self.url = f"http://127.0.0.1:{self.port}"
        environment = self._environment()
        token_options = ["--referee-token-env", "C_SYNTHETIC_REFEREE"]
        if source == "file":
            token_file = self.root / "referee.token"
            token_file.write_text(REFEREE)
            token_options = ["--referee-token-file", str(token_file)]
        self.argv = [
            str(Path(sys.executable).parent / "pkddz"),
            "serve",
            str(path),
            *token_options,
            "--port",
            str(self.port),
        ]
        if driver_mode is not None:
            self.argv = [
                sys.executable,
                "-m",
                "tests.server.bootstrap.serve_driver_process",
                str(path),
                str(self.port),
                driver_mode,
            ]
        await self._launch(environment)

    async def _launch(self, environment):
        self.process = await asyncio.create_subprocess_exec(
            *self.argv,
            env=environment,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        self.readers = [
            asyncio.create_task(self._read_output()),
            asyncio.create_task(self._read_errors()),
        ]
        await asyncio.wait_for(self.ready.wait(), 10)
        if self.process.returncode is not None:
            raise RuntimeError("Synthetic CLI did not start")

    def _environment(self):
        instrumentation = self.root / "instrumentation"
        instrumentation.mkdir()
        (instrumentation / "sitecustomize.py").write_text(PROFILE)
        environment = os.environ.copy()
        environment["PYTHONPATH"] = (
            str(instrumentation) + os.pathsep + environment.get("PYTHONPATH", "")
        )
        environment["C_SERVE_TRACE"] = "1"
        environment["C_SYNTHETIC_REFEREE"] = REFEREE
        return environment

    async def _read_output(self):
        while line := await self.process.stdout.readline():
            decoded = line.decode()
            self.stdout.append(decoded)
            with (self.root / "stdout.log").open("a") as stream:
                stream.write(decoded)
            if decoded.startswith("C_TRACE "):
                self.events.append(json.loads(decoded.removeprefix("C_TRACE ")))
                self.changed.set()

    async def _read_errors(self):
        while line := await self.process.stderr.readline():
            decoded = line.decode()
            self.stderr.append(decoded)
            with (self.root / "stderr.log").open("a") as stream:
                stream.write(decoded)
            if "Uvicorn running on" in decoded:
                self.ready.set()
        self.ready.set()

    async def wait_event(self, event, **facts):
        """事件驱动等明确观察，不轮询端口或 sleep。"""

        async def wait():
            while True:
                self.changed.clear()
                row = self._matching_event(event, facts)
                if row is not None:
                    return row
                await self.changed.wait()

        return await asyncio.wait_for(wait(), 10)

    def _matching_event(self, event, facts):
        for row in self.events:
            if row["event"] == event and facts.items() <= row.items():
                return row
        return None

    def terminate(self):
        """只向实际 CLI PID 发送一次 SIGTERM，不用进程组掩盖转发问题。"""
        self.process.send_signal(signal.SIGTERM)

    async def finish(self):
        """等待本服务退出，完整保存 stdout/stderr/身份/实际 argv。"""
        code = await asyncio.wait_for(self.process.wait(), 10)
        await asyncio.gather(*self.readers)
        (self.root / "stdout.log").write_text("".join(self.stdout))
        (self.root / "stderr.log").write_text("".join(self.stderr))
        (self.root / "process.json").write_text(
            json.dumps(
                {
                    "pid": self.process.pid,
                    "argv": self.argv,
                    "exit": code,
                    "events": self.events,
                },
                indent=2,
            )
        )
        return code
