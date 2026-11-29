"""把本卡运行中的实际身份、SQL 与已发送 WS 事实保存到新测试目录。"""

import json

from pkddz.store import read_llm_calls


def write_facts(instance, name, *, tasks=(), frames=()):
    """只记录本机合成数据；不根据最终结果伪造 Task 身份或传输事实。"""
    connection = instance.registry.database.connection
    facts = {
        "events": instance.events(),
        "audit": [
            call.model_dump(mode="json") for call in read_llm_calls(connection, "game")
        ],
        "tasks": [task_fact(task) for task in tasks],
        "gates": [gate_fact(pair) for pair in instance.gates.items()],
        "ws_frames": frames,
        "connection_id": id(connection),
    }
    (instance.path.parent / (name + ".json")).write_text(
        json.dumps(facts, indent=2, ensure_ascii=False) + "\n"
    )


def task_fact(task):
    """身份与结束事实均来自原 Task 的公开 API。"""
    return {
        "id": id(task),
        "name": task.get_name(),
        "done": task.done(),
        "cancelled": task.cancelled(),
    }


def gate_fact(pair):
    """这些可见证字段属于 server gate，绝不探读 agents 私有归属。"""
    key, gate = pair
    runtime = gate.driver.runtime
    bridge = gate.bridge
    return {
        "game": key[0],
        "seat": int(key[1]),
        "gate_id": id(gate),
        "bridge_id": id(bridge),
        "turn_id": bridge.turn_id,
        "engine_id": id(runtime.engine),
        "connection_id": id(runtime.database.connection),
        "lock_id": id(runtime.tools.lock),
        "budget_id": id(bridge.budget),
        "manual_hold": gate.driver.manual_hold,
        "isolated": gate.driver.isolated,
        "owned_seq": gate.owned_suspension_seq,
    }


def write_bridge_trace(instance, bridges):
    """保留每个真实回合的七字段引用及唯一 Task 的实际进程身份。"""
    records = [bridge_fact(row) for row in bridges]
    (instance.path.parent / "bridge-trace.json").write_text(
        json.dumps(records, indent=2) + "\n"
    )


def bridge_fact(row):
    turn_id, bridge, turn, task = row
    return {
        "game": bridge.session.game_id,
        "seat": int(bridge.session.seat),
        "turn": turn_id,
        "turn_runtime_id": id(turn),
        "bridge_id": id(bridge),
        "engine_id": id(bridge.session.tools.engine),
        "connection_id": id(bridge.session.tools.connection),
        "lock_id": id(bridge.session.tools.lock),
        "budget_id": id(bridge.budget),
        "task_id": id(task),
    }
