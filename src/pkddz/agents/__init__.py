"""选手接入：统一工具层、测试 bot、LLM 适配器、MCP。"""

from pkddz.agents.audit.agent_cost import (
    PricingError,
    TokenPrice,
    Unpriced,
    Usage,
    load_prices,
    require_price,
)
from pkddz.agents.audit.agent_logging import AuditConfig
from pkddz.agents.bots import BotClock, BotDriver, Decision, greedy_bot, random_bot
from pkddz.agents.llm.provider_target import controls, model_identifier, provider_url
from pkddz.agents.performance import banter, bot_banter, personas
from pkddz.agents.runtime.agent_calls import ModelSettings
from pkddz.agents.runtime.agent_clock import TurnRuntime, provider_deadline_expired
from pkddz.agents.runtime.agent_fallback import LocalFallback
from pkddz.agents.runtime.agent_types import (
    AgentIdentity,
    ModelCallError,
    ModelUsageError,
    PlayerBoundary,
    Provider,
    ProviderAdmissionError,
    ProviderFailure,
    ProviderRequest,
    ProviderResponse,
    ProviderSuspended,
    RetryPolicy,
    ToolInvocation,
    ToolResult,
    UncertainExecutionError,
)
from pkddz.agents.runtime.base import (
    AgentFault,
    BaseAgent,
    DriverPolicy,
    RetryableProviderError,
    TurnOutcome,
)
from pkddz.agents.tooling.schema_export import (
    export_anthropic_tools,
    export_gemini_tools,
    export_mcp_tools,
    export_openai_tools,
    export_result_schemas,
)
from pkddz.agents.tooling.tool_boundary import (
    LifecycleBinding,
    PlayerToolBoundary,
    ToolLifecycle,
)
from pkddz.agents.tooling.tools import (
    TOOL_DEFINITIONS,
    GetCardCounterArgs,
    GetCardCounterResult,
    GetObservationArgs,
    GetRulesArgs,
    GetRulesResult,
    ListLegalActionsArgs,
    ListLegalActionsResult,
    Observation,
    PlayerSession,
    PlayerTools,
    SubmitActionArgs,
    SubmitActionFailure,
    SubmitActionResult,
    SubmitActionSuccess,
    ToolDefinition,
    ToolInputError,
    basic_content_filter,
    dispatch,
)

__all__ = [
    "TOOL_DEFINITIONS",
    "AgentFault",
    "AgentIdentity",
    "AuditConfig",
    "BaseAgent",
    "BotClock",
    "BotDriver",
    "Decision",
    "DriverPolicy",
    "GetCardCounterArgs",
    "GetCardCounterResult",
    "GetObservationArgs",
    "GetRulesArgs",
    "GetRulesResult",
    "LifecycleBinding",
    "ListLegalActionsArgs",
    "ListLegalActionsResult",
    "LocalFallback",
    "ModelCallError",
    "ModelSettings",
    "ModelUsageError",
    "Observation",
    "PlayerBoundary",
    "PlayerSession",
    "PlayerToolBoundary",
    "PlayerTools",
    "PricingError",
    "Provider",
    "ProviderAdmissionError",
    "ProviderFailure",
    "ProviderRequest",
    "ProviderResponse",
    "ProviderSuspended",
    "RetryPolicy",
    "RetryableProviderError",
    "SubmitActionArgs",
    "SubmitActionFailure",
    "SubmitActionResult",
    "SubmitActionSuccess",
    "TokenPrice",
    "ToolDefinition",
    "ToolInputError",
    "ToolInvocation",
    "ToolLifecycle",
    "ToolResult",
    "TurnOutcome",
    "TurnRuntime",
    "UncertainExecutionError",
    "Unpriced",
    "Usage",
    "basic_content_filter",
    "dispatch",
    "export_anthropic_tools",
    "export_gemini_tools",
    "export_mcp_tools",
    "export_openai_tools",
    "export_result_schemas",
    "greedy_bot",
    "load_prices",
    "provider_deadline_expired",
    "random_bot",
    "require_price",
]


from pkddz.agents.audit.agent_logging import AuditSink
from pkddz.agents.bidding import bid_models, bid_prompts, bid_schema, bid_tools
from pkddz.agents.bots import bid_bots
from pkddz.agents.runtime.agent_submission import SubmissionBinding

__all__ += [
    "AuditSink",
    "SubmissionBinding",
    "bid_bots",
    "bid_models",
    "bid_prompts",
    "bid_schema",
    "bid_tools",
]
__all__ += ["personas"]

__all__ += ["controls", "model_identifier", "provider_url"]

__all__ += ["banter", "bot_banter"]
