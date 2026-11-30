"""agents 层显式网关协议工厂；预检完成前不创建网络资源。"""

from pkddz.agents.gateway_native import GatewayClaudeProvider, GatewayGeminiProvider
from pkddz.agents.responses_agent import ResponsesProvider
from pkddz.agents.sdk_config import SDKConfig
from pkddz.agents.sdk_http import SDKHTTP

type GatewayProvider = ResponsesProvider | GatewayClaudeProvider | GatewayGeminiProvider
type _ProviderClass = (
    type[ResponsesProvider] | type[GatewayClaudeProvider] | type[GatewayGeminiProvider]
)


def create_gateway_provider(config: SDKConfig) -> GatewayProvider:
    """只接受批准profile，不猜测协议、模型或改用其它供应商。"""
    if config.gateway is None:
        raise ValueError("必须显式配置网关")
    providers: dict[str, _ProviderClass] = {
        "responses": ResponsesProvider,
        "messages": GatewayClaudeProvider,
        "generateContent": GatewayGeminiProvider,
    }
    provider = providers[config.gateway.protocol]
    checked = provider.preflight(config)
    return provider(checked, SDKHTTP.live())
