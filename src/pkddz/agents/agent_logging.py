"""agents 层对真实 SQLite 调用日志的完整脱敏写入与精确费用审计。"""

import sqlite3
from collections.abc import Callable
from dataclasses import asdict, dataclass
from decimal import Decimal

from pkddz.agents.agent_cost import TokenPrice, Usage, add_cost
from pkddz.agents.agent_messages import safe_json
from pkddz.agents.agent_types import (
    AgentIdentity,
    ProviderRequest,
    ProviderResponse,
    RetryableProviderError,
)
from pkddz.store import JsonObject, LlmCall, append_llm_call


@dataclass(frozen=True)
class AuditConfig:
    """绑定真实 store、身份、已确认价格和注入 UTC 时刻。"""

    connection: sqlite3.Connection
    identity: AgentIdentity
    price: TokenPrice
    timestamp: Callable[[], str]
    secrets: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """缺少已确认价格时在任何供应商调用前拒绝启动。"""
        if not isinstance(self.price, TokenPrice):
            raise ValueError("必须显式注入模型价格")
        identity = self.identity
        values = (identity.game_id, identity.agent_id, identity.model_id)
        if any(safe_json(value, self.secrets) != value for value in values):
            raise ValueError("身份或模型标量包含凭证，拒绝启动")


@dataclass(frozen=True)
class AttemptRecord:
    """一次真正供应商执行的完整输入/输出和失败；不记录退避为延迟。"""

    request: ProviderRequest
    response: ProviderResponse | None
    latency_ms: int
    ts: str
    error: BaseException | None = None


class CallAudit:
    """每座位局内可变费用累计；未知 usage 显式破坏完整性保证。

    store 的 cost_usd 必须是 float；未知费用用兼容标量0并同时写
    accounting.complete=false、exact_cost_usd=null 和 error 标记。
    调用方必须检查 cost_complete，不能把该标量当费用上限保证。
    """

    def __init__(self, config: AuditConfig) -> None:
        """不读秘密或当前价格；仅使用已注入的值。"""
        self.config = config
        self.known_cost_usd = Decimal(0)
        self.cost_complete = True

    def append(self, turn_id: int, record: AttemptRecord) -> None:
        """每次真正执行恰写一条；SQLite/脱敏失败响亮向上传播。"""
        usage = _usage(record)
        exact = None
        cost = Decimal(0)
        if usage is not None:
            cost = self.config.price.cost(usage)
            exact = str(cost)
        response = _response(record)
        response["accounting"] = self._accounting(exact)
        call = self._call(turn_id, record, usage, response)
        append_llm_call(self.config.connection, call, secrets=self.config.secrets)
        self.known_cost_usd = add_cost(self.known_cost_usd, cost)
        self.cost_complete = self.cost_complete and exact is not None

    def _accounting(self, exact: str | None) -> JsonObject:
        price = self.config.price
        return {
            "complete": exact is not None,
            "exact_cost_usd": exact,
            "usd_per_million": {
                "input": str(price.input),
                "output": str(price.output),
                "cached_input": str(price.cached_input),
            },
        }

    def _call(
        self,
        turn_id: int,
        record: AttemptRecord,
        usage: Usage | None,
        response: JsonObject,
    ) -> LlmCall:
        tokens = Usage(0, 0)
        cost = Decimal(0)
        if usage is not None:
            tokens = usage
            cost = self.config.price.cost(usage)
        identity = self.config.identity
        return LlmCall(
            game_id=identity.game_id,
            turn_id=turn_id,
            seat=int(identity.seat),
            agent_id=identity.agent_id,
            request=safe_json(_request(record.request), self.config.secrets),
            response=safe_json(response, self.config.secrets),
            input_tokens=tokens.input_tokens,
            output_tokens=tokens.output_tokens,
            cost_usd=float(cost),
            latency_ms=record.latency_ms,
            error=_error(record, usage),
            ts=record.ts,
        )


def _request(request: ProviderRequest) -> JsonObject:
    return {
        "request_id": request.request_id,
        "attempt_id": request.attempt_id,
        "model_id": request.model_id,
        "params": request.params,
        "messages": list(request.messages),
        "tools": list(request.tools),
    }


def _response(record: AttemptRecord) -> JsonObject:
    response = record.response
    if response is None:
        return {"output": None, "usage": None}
    usage = None
    if response.usage is not None:
        usage = asdict(response.usage)
    return {
        "text": response.text,
        "tool_calls": [asdict(call) for call in response.calls],
        "raw": response.raw,
        "usage": usage,
    }


def _usage(record: AttemptRecord) -> Usage | None:
    if record.response is not None:
        return record.response.usage
    if isinstance(record.error, RetryableProviderError):
        return record.error.usage
    return None


def _error(record: AttemptRecord, usage: Usage | None) -> str | None:
    message = None
    if record.error is not None:
        message = f"{type(record.error).__name__}: {record.error}"
    if usage is None:
        message = f"UNACCOUNTED_USAGE; {message}"
    return message
