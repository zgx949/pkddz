"""agents 层对真实 SQLite 调用日志的完整脱敏写入与精确费用审计。"""

import json
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from decimal import Decimal
from typing import Protocol

from pkddz.agents.audit.agent_cost import TokenPrice, Unpriced, Usage, add_cost
from pkddz.agents.audit.agent_errors import error_graph
from pkddz.agents.audit.agent_messages import safe_json
from pkddz.agents.runtime.agent_types import (
    AgentIdentity,
    ModelCallError,
    ProviderRequest,
    ProviderResponse,
    RetryableProviderError,
)
from pkddz.store import JsonObject, LlmCall, append_llm_call, read_llm_calls


class AuditSink(Protocol):
    """同一 CallAudit 的持久边界；不是第二套审计或费用计算。"""

    def read_calls(self, game_id: str) -> Sequence[LlmCall]:
        """读取已完成调用供 attempt 去重核验。"""
        ...

    def append_call(self, call: LlmCall, secrets: Sequence[str] = ()) -> int:
        """发布完整脱敏调用，失败必须抛出且不重新请求供应商。"""
        ...


@dataclass(frozen=True)
class AuditConfig:
    """绑定真实 store、身份、已确认价格和注入 UTC 时刻。"""

    connection: sqlite3.Connection
    identity: AgentIdentity
    price: TokenPrice | Unpriced
    timestamp: Callable[[], str]
    secrets: tuple[str, ...] = ()
    sink: AuditSink | None = None
    on_failure: Callable[[], None] | None = None

    def __post_init__(self) -> None:
        """缺少已确认价格时在任何供应商调用前拒绝启动。"""
        if not isinstance(self.price, (TokenPrice, Unpriced)):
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
        self._usage_complete = True
        self._pending: dict[str, tuple[int, AttemptRecord]] = {}
        self._prepared: dict[str, LlmCall] = {}
        self._completed: set[str] = set()

    @property
    def cost_complete(self) -> bool:
        """待审计支出或未知 usage 都使费用保证不完整，不能当已知零。"""
        return self._usage_complete and not self._pending

    def append(self, turn_id: int, record: AttemptRecord) -> None:
        """先保留待审计事实，再查证/写入；写入后异常可核验恢复且不二计。"""
        try:
            self._append(turn_id, record)
        except BaseException:
            if self.config.on_failure is not None:
                self.config.on_failure()
            raise

    def _append(self, turn_id: int, record: AttemptRecord) -> None:
        attempt = record.request.attempt_id
        if attempt in self._completed:
            return
        turn_id, record = self._pending.setdefault(attempt, (turn_id, record))
        if attempt not in self._prepared:
            self._prepared[attempt] = self._prepare_call(turn_id, record)
        call = self._prepared[attempt]
        self._write_once(call, attempt)
        self._settle(call)
        self._completed.add(attempt)
        del self._pending[attempt]
        del self._prepared[attempt]

    def retry_pending(self) -> None:
        """SQL 修复后仅补写/核验内存待审计事实，不重新调用供应商。"""
        for turn_id, record in tuple(self._pending.values()):
            self.append(turn_id, record)

    def _settle(self, call: LlmCall) -> None:
        # 按已经冻结并核对的审计事实累计，不能在恢复时重读可变异常属性。
        if not isinstance(call.response, dict):
            raise RuntimeError("缺少审计费用事实")
        accounting = call.response.get("accounting")
        if not isinstance(accounting, dict):
            raise RuntimeError("缺少审计费用完整性事实")
        exact = accounting.get("exact_cost_usd")
        if isinstance(exact, str):
            self.known_cost_usd = add_cost(self.known_cost_usd, Decimal(exact))
        else:
            self._usage_complete = False

    def _prepare_call(self, turn_id: int, record: AttemptRecord) -> LlmCall:
        usage = _usage(record)
        exact = None
        if usage is not None and isinstance(self.config.price, TokenPrice):
            exact = str(self.config.price.cost(usage))
        response = _response(record)
        response["error"] = error_graph(record.error, self.config.secrets)
        response["accounting"] = self._accounting(exact)
        return self._call(turn_id, record, usage, response)

    def _write_once(self, call: LlmCall, attempt: str) -> None:
        sink = self.config.sink
        if sink is None:
            candidates = read_llm_calls(self.config.connection, call.game_id)
        else:
            candidates = list(sink.read_calls(call.game_id))
        matches = [
            candidate for candidate in candidates if _same_attempt(candidate, attempt)
        ]
        if not matches:
            if sink is None:
                append_llm_call(
                    self.config.connection, call, secrets=self.config.secrets
                )
            else:
                sink.append_call(call, self.config.secrets)
            return
        expected = call.model_dump(exclude={"id"})
        if len(matches) != 1 or matches[0].model_dump(exclude={"id"}) != expected:
            raise RuntimeError("审计 attempt 存在冲突，须外部对账")

    def _accounting(self, exact: str | None) -> JsonObject:
        price = self.config.price
        if isinstance(price, Unpriced):
            return {
                "complete": False,
                "exact_cost_usd": None,
                "usd_per_million": None,
                "reason": price.reason,
            }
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
        if usage is not None and isinstance(self.config.price, TokenPrice):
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
            error=_error(record, usage, self.config.secrets),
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
    usage = None
    known = _usage(record)
    if known is not None:
        usage = asdict(known)
    if response is None:
        return {"output": None, "usage": usage}
    return {
        "text": response.text,
        "tool_calls": [asdict(call) for call in response.calls],
        "raw": response.raw,
        "usage": usage,
    }


def _usage(record: AttemptRecord) -> Usage | None:
    if record.response is not None:
        return record.response.usage
    if isinstance(record.error, (RetryableProviderError, ModelCallError)):
        return record.error.usage
    return None


def _error(
    record: AttemptRecord, usage: Usage | None, secrets: tuple[str, ...]
) -> str | None:
    message = None
    if record.error is not None:
        message = json.dumps(error_graph(record.error, secrets), ensure_ascii=False)
    if usage is None:
        if (
            record.response is not None
            and record.response.raw.get("invalid_response") is True
        ):
            message = "供应商响应格式错误或使用量不完整"
            if record.response.raw.get("failure_kind") == "refusal":
                message = "供应商内容审核拒答"
        message = f"UNACCOUNTED_USAGE; {message}"
    return message


def _same_attempt(call: LlmCall, attempt: str) -> bool:
    return isinstance(call.request, dict) and call.request.get("attempt_id") == attempt
