"""agents 层 DeepSeek bid-v1 三工具声明；旧五工具导出保持不变。"""

from pydantic import JsonValue, TypeAdapter

from pkddz.agents.bidding.bid_models import EmptyBidArgs, SubmitBidArgs
from pkddz.store import JsonObject

_OBJECT = TypeAdapter(dict[str, JsonValue])


def export_bid_openai_tools() -> list[JsonObject]:
    """按固定顺序返回独立声明，不导入 SDK 或执行任何 IO。"""
    return [
        _tool("get_bid_rules", "读取本场叫抢规则", EmptyBidArgs.model_json_schema()),
        _tool(
            "get_bid_observation",
            "读取本人当前竞叫观测",
            EmptyBidArgs.model_json_schema(),
        ),
        _tool(
            "submit_bid",
            "提交当前决策的合法叫抢动作",
            SubmitBidArgs.model_json_schema(),
        ),
    ]


def _tool(name: str, description: str, schema: dict[str, object]) -> JsonObject:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": _OBJECT.validate_python(schema),
            "strict": False,
        },
    }
