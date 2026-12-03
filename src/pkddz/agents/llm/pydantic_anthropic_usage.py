"""Anthropic 原始流式 usage 完整性；未知计数不进入业务计费。"""

from collections.abc import Sequence
from dataclasses import dataclass, field, fields

from anthropic.types.beta import (
    BetaMessageDeltaUsage,
    BetaRawMessageDeltaEvent,
    BetaRawMessageStartEvent,
    BetaUsage,
)
from pydantic_ai.messages import ModelResponse
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.models.anthropic import (
    AnthropicModel,
    AnthropicModelSettings,
    AnthropicStreamedResponse,
)
from pydantic_ai.models.anthropic._streaming import AnthropicEventStream
from pydantic_ai.models.anthropic._threads import ThreadRecord
from pydantic_ai.usage import RequestUsage


def _known(value: object) -> bool:
    return type(value) is int and value >= 0


@dataclass
class _UsageStream(AnthropicStreamedResponse):
    _complete_usage: bool = field(default=True, init=False)
    _start_seen: bool = field(default=False, init=False)
    _delta_seen: bool = field(default=False, init=False)

    def _map_message_start(self, event: BetaRawMessageStartEvent) -> None:
        message = event.message
        if message is not None:
            self._start_seen = True
            usage = message.usage
            if not all(
                _known(getattr(usage, key, None))
                for key in ("input_tokens", "output_tokens")
            ):
                self._complete_usage = False
                # 仅供 SDK 继续解析元数据；get() 丢弃此解析占位，不作为实际计数。
                safe = BetaUsage(input_tokens=0, output_tokens=0)
                event = event.model_copy(
                    update={"message": message.model_copy(update={"usage": safe})}
                )
        super()._map_message_start(event)

    def _map_message_delta(self, event: BetaRawMessageDeltaEvent) -> None:
        self._delta_seen = True
        usage = event.usage
        complete = _known(getattr(usage, "output_tokens", None))
        # 正常 delta 只报告输出计数，输入计数由 message_start 提供。
        if usage is not None and "input_tokens" in usage.model_fields_set:
            complete = complete and _known(usage.input_tokens)
        if not complete:
            self._complete_usage = False
            event = event.model_copy(
                update={"usage": BetaMessageDeltaUsage(output_tokens=0)}
            )
        super()._map_message_delta(event)

    def get(self) -> ModelResponse:
        response = super().get()
        complete = self._complete_usage and self._start_seen and self._delta_seen
        response.metadata = {
            **(response.metadata or {}),
            "pkddz_usage_complete": complete,
        }
        return response

    @property
    def usage(self) -> RequestUsage:
        if self._complete_usage and self._start_seen and self._delta_seen:
            return super().usage
        return RequestUsage(unmeasured_requests=1)


class UsageAnthropicModel(AnthropicModel):
    """沿用原生流生命周期和内容校验，仅在原始 usage 入口记录完整性。"""

    async def _process_streamed_response(  # noqa: PLR0913 — 保持原生扩展点签名
        self,
        response: AnthropicEventStream,
        model_request_parameters: ModelRequestParameters,
        model_settings: AnthropicModelSettings,
        history_fetched_pages: Sequence[tuple[str, str]] = (),
        *,
        code_execution_in_open_turn: bool = False,
        thread_record: ThreadRecord | None = None,
    ) -> AnthropicStreamedResponse:
        native = await super()._process_streamed_response(
            response,
            model_request_parameters,
            model_settings,
            history_fetched_pages,
            code_execution_in_open_turn=code_execution_in_open_turn,
            thread_record=thread_record,
        )
        checked = _UsageStream(
            **{
                item.name: getattr(native, item.name)
                for item in fields(native)
                if item.init
            }
        )
        checked.canonical_system = native.canonical_system
        return checked
