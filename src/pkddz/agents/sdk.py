"""可选 llm extra 门面；四家供应商统一使用 PydanticAI。"""

from pkddz.agents.llm.gateway_profile import GatewayProfile
from pkddz.agents.llm.gateway_tools import gateway_tools, protocol_tools
from pkddz.agents.llm.pydantic_provider import (
    PydanticProvider,
    create_deepseek_provider,
    create_gateway_provider,
)
from pkddz.agents.llm.sdk_config import SDKConfig

__all__ = [
    "GatewayProfile",
    "PydanticProvider",
    "SDKConfig",
    "create_deepseek_provider",
    "create_gateway_provider",
    "gateway_tools",
    "protocol_tools",
]
