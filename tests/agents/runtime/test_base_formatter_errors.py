"""F5-A/B：真实公开入口的标准异常格式化与构造器身份边界。"""

import asyncio
import sqlite3
import traceback
from types import FunctionType
from uuid import uuid4

import pytest
from tests.agents.runtime.base_fixtures import Harness

from pkddz.agents.audit.agent_errors import SanitizedBoundaryError
from pkddz.engine import GameStatus
from pkddz.store import read_llm_calls


async def _public_failure(harness, error, entry):
    if entry == "run_turn":
        return await harness.run()
    with pytest.raises(RuntimeError, match="initial pause"):
        await harness.run()

    async def resume_failure():
        raise error

    harness.boundary.resume = resume_failure
    return await harness.agent.resume()


def _harness(path, error, entry, marker):
    first = error
    if entry == "resume":
        first = RuntimeError("initial pause")
    return Harness(path, [(1, first)], secrets=(marker,))


def _syntax_error(marker, field="text", kind=SyntaxError):
    error = kind("invalid syntax", ("synthetic.py", 1, 1, "bad syntax\n", 1, 3))
    value = marker
    if field == "text":
        value += "\n"
    setattr(error, field, value)
    return error


def _wrap(error, location):
    if location == "group":
        return ExceptionGroup("syntax group", [error])
    if location == "direct":
        return error
    outer = RuntimeError("outer failure")
    if location == "cause":
        outer.__cause__ = error
    if location == "context":
        outer.__context__ = error
    return outer


@pytest.mark.parametrize("entry", ["run_turn", "resume"])
@pytest.mark.parametrize("location", ["direct", "cause", "context", "group"])
async def test_hidden_syntax_source_is_safe_at_public_entry(tmp_path, entry, location):
    marker = "private-" + uuid4().hex
    syntax = _syntax_error(marker)
    assert marker not in str(syntax)
    error = _wrap(syntax, location)
    harness = _harness(tmp_path / "syntax.db", error, entry, marker)
    with pytest.raises(Exception) as caught:
        await _public_failure(harness, error, entry)
    _assert_safe(caught.value, marker)
    assert caught.value is not error
    assert _find_syntax(caught.value) is not None
    assert harness.boundary.engine.state.status == GameStatus.SUSPENDED
    if entry == "run_turn":
        log = read_llm_calls(harness.connection, "game")[0]
        assert marker not in str(log.model_dump())
        assert "[REDACTED]" in log.error


@pytest.mark.parametrize("entry", ["run_turn", "resume"])
@pytest.mark.parametrize(
    "field", ["msg", "filename", "lineno", "end_lineno", "offset", "end_offset"]
)
async def test_syntax_specialized_fields_cannot_survive_rebuilding(
    tmp_path, entry, field
):
    marker = "private-" + uuid4().hex
    error = _syntax_error(marker, field)
    harness = _harness(tmp_path / "syntax-fields.db", error, entry, marker)
    with pytest.raises(SyntaxError) as caught:
        await _public_failure(harness, error, entry)
    _assert_safe(caught.value, marker)
    assert caught.value is not error
    assert caught.value.text is None
    assert caught.value.filename is None
    assert caught.value.lineno is None
    assert caught.value.end_lineno is None
    assert caught.value.offset is None
    assert caught.value.end_offset is None


@pytest.mark.parametrize("entry", ["run_turn", "resume"])
@pytest.mark.parametrize("kind", [SyntaxError, IndentationError, TabError])
async def test_real_syntax_types_and_clean_identity_are_preserved(
    tmp_path, entry, kind
):
    marker = "private-" + uuid4().hex
    error = kind("safe syntax", ("synthetic.py", 1, 1, "safe line\n", 1, 3))
    harness = _harness(tmp_path / "clean-syntax.db", error, entry, marker)
    with pytest.raises(kind) as caught:
        await _public_failure(harness, error, entry)
    assert caught.value is error
    assert caught.value.text == "safe line\n"


@pytest.mark.parametrize("entry", ["run_turn", "resume"])
@pytest.mark.parametrize("label", ["builtins", "sqlite3"])
async def test_spoofed_module_never_authorizes_unknown_constructor(
    tmp_path, entry, label
):
    marker = "private-" + uuid4().hex
    error, constructions = _vendor_error(label, marker)
    harness = _harness(tmp_path / "vendor.db", error, entry, marker)
    with pytest.raises(SanitizedBoundaryError) as caught:
        await _public_failure(harness, error, entry)
    assert len(constructions) == 1
    assert "VendorError" in str(caught.value)
    _assert_safe(caught.value, marker)


def _vendor_error(label, marker):
    constructions = []

    class VendorError(RuntimeError):
        def __init__(self, message):
            constructions.append(True)
            super().__init__(message)

    VendorError.__module__ = label
    return VendorError(marker), constructions


@pytest.mark.parametrize("entry", ["run_turn", "resume"])
async def test_unknown_syntax_subclass_uses_safe_fallback_without_reconstructing(
    tmp_path, entry
):
    marker = "private-" + uuid4().hex
    constructions = []

    class VendorSyntaxError(SyntaxError):
        def __init__(self, *arguments):
            constructions.append(True)
            super().__init__(*arguments)

    VendorSyntaxError.__module__ = "builtins"
    error = _syntax_error(marker, kind=VendorSyntaxError)
    harness = _harness(tmp_path / "vendor-syntax.db", error, entry, marker)
    with pytest.raises(SanitizedBoundaryError) as caught:
        await _public_failure(harness, error, entry)
    assert len(constructions) == 1
    assert "VendorSyntaxError" in str(caught.value)
    _assert_safe(caught.value, marker)


@pytest.mark.parametrize("entry", ["run_turn", "resume"])
@pytest.mark.parametrize(
    "kind",
    [
        ValueError,
        RuntimeError,
        sqlite3.IntegrityError,
        sqlite3.OperationalError,
        asyncio.CancelledError,
    ],
)
async def test_known_exception_types_keep_taxonomy_after_nested_syntax_cleanup(
    tmp_path, entry, kind
):
    marker = "private-" + uuid4().hex
    error = kind("safe outer message")
    error.__cause__ = _syntax_error(marker)
    error.add_note("safe retained note")
    harness = _harness(tmp_path / "known-type.db", error, entry, marker)
    task = asyncio.create_task(_public_failure(harness, error, entry))
    with pytest.raises(kind) as caught:
        await task
    assert type(caught.value) is kind
    assert caught.value.__notes__ == ["safe retained note"]
    _assert_safe(caught.value, marker)
    if kind is asyncio.CancelledError:
        assert task.cancelled()


@pytest.mark.parametrize("entry", ["run_turn", "resume"])
async def test_standard_trace_frame_filename_is_covered_by_sensitive_detection(
    tmp_path, entry
):
    marker = "private-" + uuid4().hex
    error = _error_from_named_frame(marker)
    assert marker not in str(error)
    harness = _harness(tmp_path / "frame-name.db", error, entry, marker)
    with pytest.raises(RuntimeError) as caught:
        await _public_failure(harness, error, entry)
    assert caught.value is not error
    _assert_safe(caught.value, marker)


def _error_from_named_frame(marker):
    function = FunctionType(
        _raise_runtime.__code__.replace(co_filename=marker), globals()
    )
    try:
        function()
    except RuntimeError as error:
        return error
    raise AssertionError("fixture must raise")


def _raise_runtime():
    raise RuntimeError("ordinary failure")


def _assert_safe(error, marker):
    assert marker not in "".join(traceback.format_exception(error))
    assert marker not in str(error.args)
    assert marker not in str(getattr(error, "__notes__", ()))
    if isinstance(error, SyntaxError):
        assert marker not in str(
            (
                error.msg,
                error.text,
                error.filename,
                error.lineno,
                error.end_lineno,
                error.offset,
                error.end_offset,
            )
        )
    _assert_linked_safe(error, marker)


def _assert_linked_safe(error, marker):
    if error.__cause__ is not None:
        _assert_safe(error.__cause__, marker)
    if error.__context__ is not None:
        _assert_safe(error.__context__, marker)
    if isinstance(error, BaseExceptionGroup):
        _assert_group_safe(error, marker)


def _assert_group_safe(error, marker):
    for child in error.exceptions:
        _assert_safe(child, marker)


def _find_syntax(error):
    if isinstance(error, SyntaxError):
        return error
    if isinstance(error, BaseExceptionGroup):
        return _find_syntax(error.exceptions[0])
    link = error.__cause__ or error.__context__
    return _find_syntax(link)
