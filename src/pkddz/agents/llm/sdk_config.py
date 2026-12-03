"""agents 层官方 SDK 的显式启动门槛；不加载配置文件或默认模型/价格。"""

import os
import re
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from pydantic import SecretStr

from pkddz.agents.audit.agent_cost import TokenPrice, Unpriced
from pkddz.agents.llm.gateway_profile import GatewayProfile
from pkddz.agents.llm.provider_target import provider_url
from pkddz.agents.runtime.agent_types import AgentIdentity
from pkddz.store import JsonObject


@dataclass(frozen=True)
class SDKConfig:
    """每局每席的资源声明；费用上限只作预检，赛事硬控费属于 T15/T23。

    params 必须显式含供应商推理选择和输出上限。api_key_env 只指定一个
    凭证来源；测试使用专用名称，绝不扫描环境。价格由组装方审核后注入。
    """

    identity: AgentIdentity
    params: JsonObject
    api_key_env: str
    cost_cap_usd: Decimal
    price: TokenPrice | Unpriced
    call_budget: int
    tool_profile: Literal["play-v1", "bid-v1"] = "play-v1"
    budget_limit_enabled: Callable[[], bool] | None = None
    gateway: GatewayProfile | None = None
    base_url: str = "https://api.deepseek.com"
    api_key: SecretStr | None = None


def validate_config(config: SDKConfig) -> SDKConfig:
    """在构造任何客户端前拒绝资源缺项，复制可变参数。"""
    if config.tool_profile not in ("play-v1", "bid-v1"):
        raise ValueError("未知工具 profile")
    if not config.identity.model_id.strip():
        raise ValueError("必须显式提供非空模型 ID")
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*", config.api_key_env):
        raise ValueError("必须指定受控凭证环境变量名")
    cap = config.cost_cap_usd
    if not isinstance(cap, Decimal) or not cap.is_finite() or cap <= 0:
        raise ValueError("必须显式提供有限正费用上限")
    if not isinstance(config.price, (TokenPrice, Unpriced)):
        raise ValueError("必须注入经确认的 TokenPrice")
    provider_url(config.base_url)
    if (
        isinstance(config.price, Unpriced)
        and config.gateway is None
        and config.api_key is None
    ):
        raise ValueError("未知价格只允许显式网关配置")
    if type(config.call_budget) is not int or config.call_budget <= 0:
        raise ValueError("必须显式提供有限正调用预算")
    return deepcopy(config)


def credential(config: SDKConfig) -> str:
    """只读取调用方指定的一项；错误不包含名称、值或原始异常。"""
    if config.api_key is not None:
        return config.api_key.get_secret_value()
    if config.gateway is not None:
        return config.gateway.api_key.get_secret_value()
    key = os.environ.get(config.api_key_env)
    if not key or not key.strip():
        raise ValueError("受控环境变量缺少凭证")
    return key


def positive_int(value: object) -> int:
    """要求显式正整数，不接受 bool 或隐式转换。"""
    if type(value) is not int or value <= 0:
        raise ValueError("必须提供正整数输出上限")
    return value
