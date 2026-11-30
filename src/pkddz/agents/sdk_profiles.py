"""agents 层固定 profile 选择；不构造客户端或更改传输/usage。"""

from pkddz.agents.bid_schema import export_bid_openai_tools
from pkddz.agents.schema_export import export_openai_tools
from pkddz.agents.sdk_config import SDKConfig
from pkddz.store import JsonObject


def deepseek_tools(config: SDKConfig) -> list[JsonObject]:
    """DeepSeek 是首版唯一支持 bid-v1 的供应商。"""
    if config.gateway is not None:
        raise ValueError("DeepSeek 不接受网关凭证")
    if config.tool_profile == "bid-v1":
        return export_bid_openai_tools()
    require_play_profile(config)
    return export_openai_tools()


def require_play_profile(config: SDKConfig) -> None:
    """在凭据读取、HTTP 绑定及客户端构造前静态拒绝非 play-v1。"""
    if config.gateway is not None:
        raise ValueError("官方适配器不接受网关凭证")
    if config.tool_profile != "play-v1":
        raise ValueError("此供应商仅支持 play-v1")
