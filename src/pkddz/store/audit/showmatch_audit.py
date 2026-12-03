"""store 层独立 bid 调用审计 sink：完整脱敏、attempt 幂等、原子失败封闭。"""

from collections.abc import Callable, Sequence
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal

from pydantic import Field, StrictInt, TypeAdapter

from pkddz.store.models import JsonObject, LlmCall, StoreError
from pkddz.store.security.redact import redact, validate_scalar_secrets
from pkddz.store.showmatch import (
    Journal,
    JournalOwner,
    Record,
    ShowModel,
    append_showmatch_batch,
    canonical_json,
    thaw_json,
)

__all__ = ["ShowmatchAuditSink", "validate_audit_call"]
_OBJECT = TypeAdapter(JsonObject)


class _AuditedPayload(ShowModel):
    """审计叶自有的四字段严格信封，不承担 engine 状态归约。"""

    decision_id: Annotated[StrictInt, Field(ge=1)]
    physical_seat: Annotated[StrictInt, Field(ge=0, le=2)]
    seat_space: Literal["physical"]
    call: LlmCall


def _object(value: object) -> JsonObject:
    return _OBJECT.validate_python(value)


def _identifier(request: JsonObject, name: str) -> str:
    value = request.get(name)
    if not isinstance(value, str) or not value:
        raise StoreError("审计缺少请求身份")
    return value


def _accounting(call: LlmCall) -> None:
    response = _object(call.response)
    accounting = _object(response.get("accounting"))
    complete = accounting.get("complete")
    exact = accounting.get("exact_cost_usd")
    if type(complete) is not bool:
        raise StoreError("审计缺少费用完整性")
    if accounting.get("reason") == "unpriced_gateway":
        _unpriced(call, response, accounting)
        return
    _prices(accounting)
    if not complete:
        if exact is not None or call.cost_usd != 0 or response.get("usage") is not None:
            raise StoreError("未知费用不能冒充已知费用")
        return
    if not isinstance(exact, str):
        raise StoreError("审计缺少精确费用")
    try:
        amount = Decimal(exact)
    except InvalidOperation as error:
        raise StoreError("审计费用无效") from error
    if not amount.is_finite() or amount < 0 or float(amount) != call.cost_usd:
        raise StoreError("审计精确费用冲突")
    _usage(call, response)


def _unpriced(call: LlmCall, response: JsonObject, accounting: JsonObject) -> None:
    required = {"complete", "exact_cost_usd", "usd_per_million", "reason"}
    if (
        not required <= accounting.keys()
        or accounting.get("complete") is not False
        or accounting.get("exact_cost_usd") is not None
        or accounting.get("usd_per_million") is not None
        or call.cost_usd != 0
    ):
        raise StoreError("未定价费用不能冒充已知费用")
    if response.get("usage") is not None:
        _usage(call, response)
    elif call.input_tokens != 0 or call.output_tokens != 0:
        raise StoreError("未知usage不能伪造计数")


def _usage(call: LlmCall, response: JsonObject) -> None:
    usage = _object(response.get("usage"))
    if any(
        type(usage.get(key)) is not int for key in ("input_tokens", "output_tokens")
    ):
        raise StoreError("审计 usage 必须为严格整数")
    if (usage.get("input_tokens"), usage.get("output_tokens")) != (
        call.input_tokens,
        call.output_tokens,
    ):
        raise StoreError("审计 usage 冲突")
    cached = usage.get("cached_input_tokens", 0)
    if type(cached) is not int or not 0 <= cached <= call.input_tokens:
        raise StoreError("审计缓存 token 必须是输入范围内的非负整数")


def _prices(accounting: JsonObject) -> None:
    prices = _object(accounting.get("usd_per_million"))
    if set(prices) != {"input", "output", "cached_input"}:
        raise StoreError("审计缺少完整价格见证")
    for value in prices.values():
        _price(value)


def _price(value: object) -> None:
    if not isinstance(value, str):
        raise StoreError("审计价格必须是十进制文本")
    try:
        price = Decimal(value)
    except InvalidOperation:
        raise StoreError("审计价格无效") from None
    if not price.is_finite() or price < 0:
        raise StoreError("审计价格必须有限且非负")


def _prepare(call: LlmCall, secrets: Sequence[str]) -> LlmCall:
    request = _object(call.request)
    identity = (
        call.game_id,
        call.agent_id,
        call.ts,
        _identifier(request, "request_id"),
        _identifier(request, "attempt_id"),
        _identifier(request, "model_id"),
    )
    validate_scalar_secrets(identity, secrets)
    if any(redact(value, secrets=secrets) != value for value in identity):
        raise StoreError("审计身份包含凭证")
    if not {"messages", "tools", "params"} <= request.keys() or call.id is not None:
        raise StoreError("审计缺少完整请求或携带外部分配 ID")
    _request_shape(request)
    _accounting(call)
    return LlmCall.model_validate_json(
        canonical_json(redact(call.model_dump(mode="json"), secrets=secrets))
    )


def validate_audit_call(call: LlmCall, secrets: Sequence[str] = ()) -> LlmCall:
    """验证完整有限调用并返回脱敏副本；错误消息不回显原始资料。"""
    try:
        checked = LlmCall.model_validate_json(
            canonical_json(call.model_dump(mode="json"))
        )
        return _prepare(checked, secrets)
    except ValueError:
        failure = StoreError("审计结构无效")
    raise failure from None


def _call(record: Record) -> LlmCall:
    try:
        return _parse_call(record)
    except ValueError:
        failure = StoreError("审计记录无效")
    raise failure from None


def _parse_call(record: Record) -> LlmCall:
    payload = _AuditedPayload.model_validate(thaw_json(record.payload))
    call = payload.call
    if (
        payload.decision_id,
        payload.physical_seat,
        payload.seat_space,
        record.game_id,
    ) != (call.turn_id, call.seat, "physical", call.game_id):
        raise StoreError("审计物理身份不一致")
    safe = validate_audit_call(call)
    if safe != call:
        raise StoreError("审计记录含未脱敏资料")
    return safe


def _request_shape(request: JsonObject) -> None:
    if not isinstance(request.get("params"), dict):
        raise StoreError("审计 params 必须为对象")
    for name in ("messages", "tools"):
        _object_array(request.get(name))


def _object_array(value: object) -> None:
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise StoreError("审计 messages/tools 必须为对象数组")


def _history(journal: Journal) -> dict[str, tuple[Record, LlmCall]]:
    calls: dict[str, tuple[Record, LlmCall]] = {}
    for record in journal.records:
        if record.type == "BidCallAudited":
            call = _call(record)
            attempt = _identifier(_object(call.request), "attempt_id")
            if attempt in calls:
                raise StoreError("审计 attempt 存在重复完成事实")
            calls[attempt] = record, call
    return calls


class ShowmatchAuditSink:
    """绑定活体 journal owner，不直接接触 SQLite 或 SDK。

    原子发布异常必须向上传播；调用方保留待审计 attempt，不再次请求模型。
    重启后的 Journal 没有 owner，故 read_calls 可在独立读取器上使用，不能写。
    """

    def __init__(
        self, source: JournalOwner | Journal, clock: Callable[[], int]
    ) -> None:
        """注入活体写者或只读前缀，比赛时间由调用者提供。"""
        self._source = source
        self._clock = clock

    @property
    def journal(self) -> Journal:
        """只读源没有写者能力；活体源返回当前原子发布的前缀。"""
        if isinstance(self._source, JournalOwner):
            return self._source.journal
        return self._source

    def read_calls(self, game_id: str) -> tuple[LlmCall, ...]:
        """返回同局完整脱敏调用的独立副本；跨局拒绝。"""
        journal = self.journal
        if game_id != journal.records[0].game_id:
            raise StoreError("审计局身份不符")
        return tuple(call for _record, call in _history(journal).values())

    def append_call(self, call: LlmCall, secrets: Sequence[str] = ()) -> int:
        """按 attempt 原子落盘；相同内容返回首次 seq，任何冲突拒绝。"""
        if not isinstance(self._source, JournalOwner):
            raise StoreError("history_readonly")
        safe = validate_audit_call(call, secrets)
        with self._source.mutex:
            self._source.validate()
            return self._append(safe, self._source)

    def _append(self, safe: LlmCall, owner: JournalOwner) -> int:
        if safe.game_id != self.journal.records[0].game_id:
            raise StoreError("审计跨局")
        attempt = _identifier(_object(safe.request), "attempt_id")
        previous = self._previous(attempt, safe)
        if previous is not None:
            return previous
        record = Record(
            game_id=safe.game_id,
            seq=len(self.journal.records),
            ts=safe.ts,
            game_clock_ms=self._clock(),
            type="BidCallAudited",
            payload={
                "decision_id": safe.turn_id,
                "physical_seat": safe.seat,
                "seat_space": "physical",
                "call": safe.model_dump(mode="json"),
            },
        )
        _call(record)
        append_showmatch_batch(owner, record.seq - 1, (record,))
        return record.seq

    def _previous(self, attempt: str, safe: LlmCall) -> int | None:
        previous = _history(self.journal).get(attempt)
        if previous is not None:
            record, call = previous
            return _same_call(record, call, safe)
        return None


def _same_call(record: Record, previous: LlmCall, safe: LlmCall) -> int:
    if previous != safe:
        raise StoreError("审计 attempt 内容冲突")
    return record.seq
