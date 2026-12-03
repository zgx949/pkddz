"""agents 层公开异常安全边界与可复核脱敏因果图，不保存原 traceback。"""

import asyncio
import sqlite3
import traceback
from collections.abc import Awaitable, Callable
from types import TracebackType
from typing import Literal, Self

from pkddz.agents.audit.agent_messages import object_copy, safe_json
from pkddz.agents.runtime.agent_types import (
    AgentFault,
    ProviderSuspended,
    RetryableProviderError,
)
from pkddz.store import JsonObject

_MESSAGE_TYPES: tuple[type[BaseException], ...] = (
    BaseException,
    Exception,
    ArithmeticError,
    AssertionError,
    AttributeError,
    BufferError,
    EOFError,
    ImportError,
    ModuleNotFoundError,
    LookupError,
    IndexError,
    KeyError,
    MemoryError,
    NameError,
    UnboundLocalError,
    OSError,
    BlockingIOError,
    ChildProcessError,
    ConnectionError,
    BrokenPipeError,
    ConnectionAbortedError,
    ConnectionRefusedError,
    ConnectionResetError,
    FileExistsError,
    FileNotFoundError,
    InterruptedError,
    IsADirectoryError,
    NotADirectoryError,
    PermissionError,
    ProcessLookupError,
    TimeoutError,
    ReferenceError,
    RuntimeError,
    NotImplementedError,
    RecursionError,
    StopAsyncIteration,
    StopIteration,
    SyntaxError,
    IndentationError,
    TabError,
    SystemError,
    TypeError,
    ValueError,
    UnicodeError,
    UnicodeDecodeError,
    UnicodeEncodeError,
    UnicodeTranslateError,
    ZeroDivisionError,
    OverflowError,
    FloatingPointError,
    SystemExit,
    KeyboardInterrupt,
    GeneratorExit,
    Warning,
    UserWarning,
    DeprecationWarning,
    PendingDeprecationWarning,
    SyntaxWarning,
    RuntimeWarning,
    FutureWarning,
    ImportWarning,
    UnicodeWarning,
    BytesWarning,
    ResourceWarning,
    EncodingWarning,
    sqlite3.Warning,
    sqlite3.Error,
    sqlite3.InterfaceError,
    sqlite3.DatabaseError,
    sqlite3.DataError,
    sqlite3.OperationalError,
    sqlite3.IntegrityError,
    sqlite3.InternalError,
    sqlite3.ProgrammingError,
    sqlite3.NotSupportedError,
)
_SYNTAX_FIELDS = (
    "msg",
    "filename",
    "lineno",
    "end_lineno",
    "text",
    "offset",
    "end_offset",
)


class SanitizedBoundaryError(RuntimeError):
    """未知自定义异常无法安全重建时，保留其类型名及脱敏错误信息。"""


def error_graph(error: BaseException | None, secrets: tuple[str, ...]) -> JsonObject:
    """序列化类型、消息、notes、cause/context 和平台分类，处理循环因果。"""
    return object_copy(safe_json(_graph(error, set()), secrets))


def _graph(error: BaseException | None, seen: set[int]) -> JsonObject:
    if error is None:
        return {}
    if id(error) in seen:
        return {"cycle": True}
    seen.add(id(error))
    result: JsonObject = {
        "type": type(error).__name__,
        "message": str(error),
        "notes": list(getattr(error, "__notes__", ())),
        "cause": _graph(error.__cause__, seen),
        "context": _graph(error.__context__, seen),
        "suppress_context": error.__suppress_context__,
        # str(SyntaxError) 不含源码行；以标准 formatter 的真实输出判定敏感性，
        # 同时覆盖位置、文件名、源帧及标准异常的附加显示字段，不捕获 locals。
        "formatted_trace": "".join(traceback.format_exception(error)),
    }
    if isinstance(error, RetryableProviderError):
        result["platform_failure"] = error.kind.value
    if isinstance(error, BaseExceptionGroup):
        result["exceptions"] = [_graph(child, seen) for child in error.exceptions]
    if isinstance(error, SyntaxError):
        result["syntax_error"] = _syntax_fields(error)
    return result


def _syntax_fields(error: SyntaxError) -> JsonObject:
    return {name: _display_field(getattr(error, name, None)) for name in _SYNTAX_FIELDS}


def _display_field(value: object) -> str | None:
    if value is None:
        return None
    return str(value)


def safe_exception(error: BaseException, secrets: tuple[str, ...]) -> BaseException:
    """非敏感异常保留原对象；敏感图重建全部链与notes，不携带原帧/上下文。"""
    graph = _graph(error, set())
    if safe_json(graph, secrets) == graph:
        return error
    return _clone(error, secrets, set())


def _clone(
    error: BaseException, secrets: tuple[str, ...], seen: set[int]
) -> BaseException:
    if id(error) in seen:
        return SanitizedBoundaryError("cyclic exception reference")
    seen.add(id(error))
    message = str(safe_json(str(error), secrets))
    clone = _new_error(error, message, secrets)
    if isinstance(error, BaseExceptionGroup):
        clone = BaseExceptionGroup(
            str(safe_json(error.message, secrets)),
            [_clone(child, secrets, seen) for child in error.exceptions],
        )
    clone.__cause__ = _clone_optional(error.__cause__, secrets, seen)
    clone.__context__ = _clone_optional(error.__context__, secrets, seen)
    clone.__suppress_context__ = error.__suppress_context__
    for note in getattr(error, "__notes__", ()):
        clone.add_note(str(safe_json(note, secrets)))
    return clone


def _clone_optional(
    error: BaseException | None, secrets: tuple[str, ...], seen: set[int]
) -> BaseException | None:
    if error is None:
        return None
    return _clone(error, secrets, seen)


def _new_error(
    error: BaseException, message: str, secrets: tuple[str, ...]
) -> BaseException:
    special = _special_error(error, message)
    if special is not None:
        return special
    name = str(safe_json(type(error).__name__, secrets))
    constructor = _trusted_constructor(error)
    if constructor is None:
        return SanitizedBoundaryError(f"{name}: {message}")
    try:
        # 只调用已知类型对象；SyntaxError(message) 不复制原 text/location/args，
        # 脱敏源码和位置仍在审计图，公开重建对象不会携带原始专用字段。
        return constructor(message)
    except (TypeError, ValueError):
        return SanitizedBoundaryError(f"{name}: {message}")


def _trusted_constructor(error: BaseException) -> type[BaseException] | None:
    for known_type in _MESSAGE_TYPES:
        if type(error) is known_type:
            return known_type
    return None


def _special_error(error: BaseException, message: str) -> BaseException | None:
    result: BaseException | None = None
    if isinstance(error, RetryableProviderError):
        result = RetryableProviderError(error.kind, message, usage=error.usage)
    elif isinstance(error, AgentFault):
        result = AgentFault(error.cause)
    elif isinstance(error, ProviderSuspended):
        result = ProviderSuspended(message)
    elif isinstance(error, asyncio.CancelledError):
        result = asyncio.CancelledError(message)
    return result


async def safe_boundary[T](
    operation: Callable[[], Awaitable[T]], secrets: tuple[str, ...]
) -> T:
    """离开 except 后抛出安全异常，防止 Python 自动挂接原秘密 context。"""
    scope = _SafeErrors(secrets)
    with scope:
        return await operation()
    # 必须在处理原异常的动态作用域外抛出，from None 仍会保留原 __context__。
    if scope.failure is None:
        raise RuntimeError("异常安全边界缺少失败事实")
    raise scope.failure


class _SafeErrors:
    """只暂存待重抛的安全异常，离开原异常动态作用域后立即重抛。"""

    def __init__(self, secrets: tuple[str, ...]) -> None:
        self.secrets = secrets
        self.failure: BaseException | None = None

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        _kind: type[BaseException] | None,
        error: BaseException | None,
        _traceback: TracebackType | None,
    ) -> Literal[True]:
        if error is not None:
            self.failure = safe_exception(error, self.secrets)
        return True
