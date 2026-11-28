"""为前端契约验证提供后端真实序列化样本；只读 engine 的边界工具。"""

from dataclasses import asdict

from pkddz.core import RulesConfig
from pkddz.engine import (
    EventRulesConfig,
    GameCreated,
    GameCreatedPayload,
    Seat,
    ToolCalled,
    ToolCalledPayload,
    build_referee_view,
    fold,
)


def backend_samples() -> dict[str, object]:
    """构造真实模型 JSON 与真实 T09 CREATED 裁判投影，不读取密钥或数据库。"""
    created = GameCreated(
        game_id="g_t28_contract",
        seq=0,
        ts="2026-11-28T00:00:00Z",
        game_clock_ms=0,
        payload=GameCreatedPayload(
            deal_id="contract_deal",
            dealset_id="contract_dealset",
            perm_idx=0,
            seat_map={"0": "agent0", "1": "agent1", "2": "agent2"},
            rules_version="r1",
            rules_config=EventRulesConfig.model_validate(asdict(RulesConfig())),
            prompt_version="v1",
        ),
    )
    return _serialized_samples(created, _tool_sample(created))


def _tool_sample(created: GameCreated) -> ToolCalled:
    # args 接受 JSON list，模型随后冻结为 tuple；不要绕过真实入参验证器。
    return ToolCalled(
        game_id=created.game_id,
        seq=3,
        ts=created.ts,
        game_clock_ms=10,
        payload=ToolCalledPayload.model_validate(
            {
                "turn_id": 1,
                "seat": Seat.LANDLORD,
                "tool": "get_observation",
                "args": {"nested": [None, True, 3, {"query": "手牌"}]},
                "ok": True,
                "ms": 10,
            }
        ),
    )


def _serialized_samples(created: GameCreated, called: ToolCalled) -> dict[str, object]:
    return {
        "events": [created.model_dump(mode="json"), called.model_dump(mode="json")],
        "referee_view": build_referee_view(fold([created]), budget=None, agents={}),
    }
