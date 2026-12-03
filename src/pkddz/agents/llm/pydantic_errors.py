"""PydanticAI 上游错误的有界公开诊断，不携带 SDK 异常或秘密上下文。"""

import re
from errno import ECONNABORTED, ECONNRESET, EHOSTUNREACH, ENETUNREACH, EPIPE, ETIMEDOUT
from socket import gaierror, herror

import httpx2
from pydantic_ai.exceptions import ModelHTTPError

from pkddz.agents.runtime.agent_types import (
    ModelCallError,
    ProviderAdmissionError,
    ProviderFailure,
    RetryableProviderError,
)
from pkddz.store import redact_dialogue

_LIMIT = 300
_RATE_LIMIT = 429
_REQUEST_TIMEOUT = 408
_SERVER_MIN = 500
_PATH = re.compile(r"(?:[A-Za-z]:)?/(?:Users|home|private|tmp|var)/[^\s\"'<>]+")
_NETWORK = (ECONNABORTED, ECONNRESET, EHOSTUNREACH, ENETUNREACH, EPIPE, ETIMEDOUT)
_NETWORK_TYPES = (httpx2.HTTPError, TimeoutError, ConnectionError, gaierror, herror)


def diagnostic(value: str, secrets: tuple[str, ...]) -> str:
    """先用既有凭据发现器脱敏，再遮蔽私有路径并截断。"""
    clean = str(redact_dialogue(value, secrets))
    return _PATH.sub("[REDACTED_PATH]", clean)[:_LIMIT]


def model_error(
    error: Exception, secrets: tuple[str, ...]
) -> ModelCallError | RetryableProviderError:
    """保留 HTTP 的真实 type/code/message；网络和协议失败同样透明。"""
    if isinstance(error, ModelHTTPError):
        return _http_error(error, secrets)
    message = diagnostic(f"{type(error).__name__}: {error}", secrets)
    return ModelCallError(message)


def network_error(
    error: Exception, secrets: tuple[str, ...]
) -> ProviderAdmissionError | ModelCallError | RetryableProviderError:
    """SDK 包装的本地程序/磁盘错误不能冒充上游断连并绕过系统保护。"""
    root: BaseException = error
    network = False
    for _depth in range(8):
        network = network or isinstance(root, _NETWORK_TYPES)
        if root.__cause__ is None:
            break
        root = root.__cause__
    message = diagnostic(f"{type(root).__name__}: {root}", secrets)
    if isinstance(root, (ValueError, TypeError, KeyError)):
        return ModelCallError(message)
    network = network or (isinstance(root, OSError) and root.errno in _NETWORK)
    if network or root is error:
        return RetryableProviderError(ProviderFailure.NETWORK, message)
    return ProviderAdmissionError(diagnostic("模型传输本地故障：" + message, secrets))


def _http_error(
    error: ModelHTTPError, secrets: tuple[str, ...]
) -> ModelCallError | RetryableProviderError:
    body = error.body
    if isinstance(body, dict):
        body = body.get("error", body)
    detail = str(body)
    category = ""
    if isinstance(body, dict):
        detail = str(body.get("message", body))
        labels = [body.get("type"), body.get("code"), body.get("status")]
        category = "/".join(dict.fromkeys(str(label) for label in labels if label))
    prefix = f"HTTP {error.status_code}"
    if category:
        prefix += f" ({category})"
    message = diagnostic(f"{prefix}: {detail}", secrets)
    if error.status_code == _RATE_LIMIT:
        return RetryableProviderError(ProviderFailure.RATE_LIMIT, message)
    if error.status_code == _REQUEST_TIMEOUT:
        return RetryableProviderError(ProviderFailure.NETWORK, message)
    if error.status_code >= _SERVER_MIN:
        return RetryableProviderError(ProviderFailure.SERVER, message)
    return ModelCallError(message)
