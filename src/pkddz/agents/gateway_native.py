"""agents 层网关 Messages/GenerateContent 传输，复用原适配器工具和原生历史。"""

from pkddz.agents.agent_types import ProviderRequest
from pkddz.agents.anthropic_agent import AnthropicProvider
from pkddz.agents.anthropic_agent import _params as anthropic_params
from pkddz.agents.gateway_http import gateway_session, protect, request
from pkddz.agents.gemini_agent import GeminiProvider
from pkddz.agents.gemini_agent import _params as gemini_params
from pkddz.agents.sdk_config import SDKConfig
from pkddz.agents.sdk_http import SDKHTTP
from pkddz.agents.sdk_json import SDKError, finite_object
from pkddz.agents.sdk_messages import block_messages
from pkddz.store import JsonObject


class GatewayClaudeProvider(AnthropicProvider):
    """继承官方响应校验与signed blocks会话，只替换显式网关HTTP边界。"""

    @staticmethod
    def preflight(config: SDKConfig) -> SDKConfig:
        """全部资源在HTTP构造前验证，不扫描SDK ambient凭据。"""
        session = gateway_session(config, "messages")
        anthropic_params(session.config.params)
        return session.config

    def __init__(self, config: SDKConfig, http: SDKHTTP) -> None:
        """复用相同SDKSession和两段发送门，实例独占历史与HTTP。"""
        checked = self.preflight(config)
        self.session = gateway_session(checked, "messages")
        self.http = http
        protect(self.session, http, self)

    async def _request(self, incoming: ProviderRequest) -> JsonObject:
        system, history = block_messages(self.session, incoming.messages, gemini=False)
        thinking, maximum = anthropic_params(incoming.params)
        return await request(
            self.http,
            {
                "model": incoming.model_id,
                "system": system,
                "messages": [*history],
                "tools": list(incoming.tools),
                "thinking": finite_object(thinking),
                "max_tokens": maximum,
                "stream": False,
            },
        )


class GatewayGeminiProvider(GeminiProvider):
    """继承原生Part/签名/调用ID校验，避免SDK无条件读取其它环境key。"""

    @staticmethod
    def preflight(config: SDKConfig) -> SDKConfig:
        """保持原推理参数约束与工具profile固定。"""
        session = gateway_session(config, "generateContent")
        gemini_params(session.config.params)
        return session.config

    def __init__(self, config: SDKConfig, http: SDKHTTP) -> None:
        """不创建自动工具/自动续生成/SDK环境凭据回落。"""
        checked = self.preflight(config)
        self.session = gateway_session(checked, "generateContent")
        self.http = http
        protect(self.session, http, self)

    async def _request(self, incoming: ProviderRequest) -> JsonObject:
        system, history = block_messages(self.session, incoming.messages, gemini=True)
        thinking, maximum = gemini_params(incoming.params)
        return await request(
            self.http,
            {
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [*history],
                "tools": list(incoming.tools),
                "generationConfig": {
                    "thinkingConfig": finite_object(
                        thinking.model_dump(by_alias=True, exclude_none=True)
                    ),
                    "maxOutputTokens": maximum,
                    "candidateCount": 1,
                },
            },
        )

    async def aclose(self) -> None:
        """取消并排干在途请求后关闭唯一拥有的HTTP。"""
        if self.session.is_busy:
            raise SDKError("请先取消并等待在途请求结束")
        self.session.is_closed = True
        await self.http.aclose()
