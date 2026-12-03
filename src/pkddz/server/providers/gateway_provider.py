"""server 层私有网关工厂与未定价预算门，不改变DeepSeek的预留结算。"""

from collections.abc import Callable
from decimal import Decimal
from typing import Literal

from pkddz.agents import (
    AgentIdentity,
    Provider,
    ProviderRequest,
    ProviderResponse,
    Unpriced,
    sdk,
)
from pkddz.server.budget.arena_cost import ArenaLedger
from pkddz.server.providers.gateway_config import (
    MODELS,
    PROTOCOLS,
    VARIABLES,
    GatewayConfig,
    GatewayCredentials,
    gateway_params,
)
from pkddz.server.providers.provider_settings import ProviderSelection


class UnpricedProvider:
    """有限调用/真实usage与费用未知并存；严格开关每次请求前重查。"""

    def __init__(
        self,
        provider: Provider,
        ledger: ArenaLedger,
        game_id: str,
        hook: Callable[[ProviderRequest], None] | None,
    ) -> None:
        """沿用共享ledger在途标记，重开预算仍受91 B1保护。"""
        self.provider, self.ledger, self.game_id, self.hook = (
            provider,
            ledger,
            game_id,
            hook,
        )

    async def complete(self, request: ProviderRequest) -> ProviderResponse:
        """未知证据先落盘；异常/取消保留证据并释放在途，不能算成零成本。"""
        self.ledger.start_unpriced(self.game_id, request.attempt_id, request.model_id)
        try:
            if self.hook is not None:
                self.hook(request)
            return await self.provider.complete(request)
        finally:
            self.ledger.finish_unlimited(self.game_id, request.attempt_id)


class GatewayModels:
    """每个server装配实例保存私有凭据；不通过API接受型号或认证配置。"""

    def __init__(self, config: GatewayConfig | None, ledger: ArenaLedger) -> None:
        """无显式gateway配置时不读取任何凭据文件。"""
        self.credentials = GatewayCredentials(config)
        self.ledger = ledger

    def config(
        self,
        identity: AgentIdentity,
        kind: str,
        profile: Literal["play-v1", "bid-v1"],
        selection: ProviderSelection | None = None,
    ) -> sdk.SDKConfig:
        """同物理选手不同阶段各有独立会话，密钥只绑定该家原生协议。"""
        key = self.credentials.keys.get(kind)
        model, origin = MODELS[kind], self.credentials.origin
        if selection is not None:
            if selection.kind != kind:
                raise ValueError("网关选手尚未配置")
            key, model, origin = (
                selection.api_key,
                selection.model_id,
                selection.base_url,
            )
        if key is None or origin is None or identity.model_id != model:
            raise ValueError("网关选手尚未配置")
        gateway = sdk.GatewayProfile.model_validate(
            {
                "base_url": origin,
                "protocol": PROTOCOLS[kind],
                "api_key": key,
            }
        )
        return sdk.SDKConfig(
            identity,
            gateway_params(kind, self.ledger.config.max_tokens),
            VARIABLES[kind],
            Decimal("1000"),
            Unpriced(),
            1000,
            tool_profile=profile,
            budget_limit_enabled=lambda: self.ledger.limit_enabled,
            gateway=gateway,
        )
