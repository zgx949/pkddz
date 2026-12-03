"""在原生 SDK 丢失字段证据前标记不完整 usage，内容仍交原生模型校验。"""

from collections.abc import Sequence

from google.genai.types import GenerateContentResponse
from openai.types import responses
from openai.types.chat import ChatCompletion
from pydantic_ai.messages import ModelMessage, ModelResponse
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.models.google import GoogleModel
from pydantic_ai.models.openai import (
    OpenAIChatModel,
    OpenAIResponsesModel,
    OpenAIResponsesModelSettings,
)


def _missing(usage: object, fields: tuple[str, str]) -> bool:
    return any(getattr(usage, field, None) is None for field in fields)


class UsageChatModel(OpenAIChatModel):
    """部分计数按缺 usage 处理；不能让 ChatCompletion 校验提前作废合法工具。"""

    def _process_response(
        self,
        response: ChatCompletion | str,
        *,
        include_raw_annotations: bool = False,
        include_unmapped_response_data: bool = False,
    ) -> ModelResponse:
        if isinstance(response, ChatCompletion) and _missing(
            response.usage, ("prompt_tokens", "completion_tokens")
        ):
            response = response.model_copy(update={"usage": None})
        return super()._process_response(
            response,
            include_raw_annotations=include_raw_annotations,
            include_unmapped_response_data=include_unmapped_response_data,
        )


class UsageResponsesModel(OpenAIResponsesModel):
    """保留缺计数证据，防止 SDK 提取器将未知字段补为零。"""

    def _process_response(
        self,
        response: responses.Response,
        model_settings: OpenAIResponsesModelSettings,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        if _missing(response.usage, ("input_tokens", "output_tokens")):
            response = response.model_copy(update={"usage": None})
        return super()._process_response(
            response, model_settings, model_request_parameters
        )


class UsageGoogleModel(GoogleModel):
    """保留 Gemini 可选计数是否缺失，不把显式零误判为缺字段。"""

    def _process_response(
        self,
        response: GenerateContentResponse,
        model_request_parameters: ModelRequestParameters,
        messages: Sequence[ModelMessage] = (),
    ) -> ModelResponse:
        if _missing(
            response.usage_metadata, ("prompt_token_count", "candidates_token_count")
        ):
            response = response.model_copy(update={"usage_metadata": None})
        return super()._process_response(response, model_request_parameters, messages)
