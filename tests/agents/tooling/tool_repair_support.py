"""T17 修复回归的异常图/原始存储检查和真实 T20 桥组装。"""

import traceback
from pathlib import Path

from test_tools_boundary import Bridge, Lifecycle

from pkddz.agents.runtime.agent_types import AgentFault, ToolInvocation
from pkddz.agents.tooling.tool_boundary import LifecycleBinding

__all__ = [
    "Bridge",
    "Lifecycle",
    "MutableLifecycle",
    "call",
    "control_operation",
    "error_text",
    "raw_storage",
]


def call(name="get_rules", args=None):
    if args is None:
        args = {}
    return ToolInvocation("repair-call", name, args)


def error_text(error):
    output = []
    pending = [error]
    seen = set()
    while pending:
        current = pending.pop()
        if current is None or id(current) in seen:
            continue
        seen.add(id(current))
        output.extend(_error_parts(current))
        pending.extend((current.__cause__, current.__context__))
    return "\n".join(output)


def _error_parts(error):
    return [
        str(error),
        repr(error),
        repr(error.args),
        repr(getattr(error, "__notes__", ())),
        "".join(traceback.format_exception(error)),
    ]


def raw_storage(table):
    path = Path(table.connection.execute("PRAGMA database_list").fetchone()[2])
    rows = table.connection.execute("SELECT payload_json FROM events").fetchall()
    return path.read_bytes() + _wal_bytes(path) + repr(rows).encode()


def _wal_bytes(path):
    wal = Path(f"{path}-wal")
    if wal.exists():
        return wal.read_bytes()
    return b""


async def control_operation(boundary, name):
    if name in ("prepare", "dispatch"):
        return await getattr(boundary, name)(call())
    if name == "fault":
        return await boundary.fault(AgentFault("timeout"))
    if name == "suspend":
        return await boundary.suspend("synthetic", cause="manual")
    return await boundary.resume()


class MutableLifecycle(Lifecycle):
    """保留错误注入条件，只允许替换声明的冻结身份快照。"""

    @property
    def binding(self) -> LifecycleBinding:
        """暴露当前声明以测试每次控制动作都重新核验。"""
        return self.current_binding

    def __init__(self, table, seat):
        """从真实父控制器取得初始快照。"""
        super().__init__(table, seat)
        self.current_binding = self._binding
