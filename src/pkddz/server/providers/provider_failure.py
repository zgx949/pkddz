"""只读脱敏故障摘要，保留真实供应商诊断，不返回 traceback。"""

import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from pkddz.store import redact_dialogue, showmatch

_STATUS = re.compile(r"(?:供应商返回 )?HTTP ([1-5][0-9]{2})")
_PATH = re.compile(r"(?:[A-Za-z]:)?/(?:Users|home|private|tmp|var)/[^\s\"'<>]+")


def failure_summary(database: Path, game_id: str) -> str | None:
    """只读取最后一次模型调用的错误，恢复成功不留下旧故障。"""
    with closing(
        sqlite3.connect(f"{database.absolute().as_uri()}?mode=ro", uri=True)
    ) as connection:
        connection.execute("PRAGMA query_only = ON")
        row = connection.execute(
            "SELECT error FROM llm_calls "
            "WHERE game_id=? "
            "AND COALESCE(json_extract(request_json, '$.model_id'), '') "
            "NOT IN ('greedy_bot', 'random_bot') ORDER BY id DESC LIMIT 1",
            (game_id,),
        ).fetchone()
    if row is None or row[0] is None:
        return None
    return classify_failure(str(row[0]))


def classify_failure(value: str) -> str:
    """还原脱敏上游诊断，同时兼容历史审计的故障分类。"""
    message = _message(value)
    if message.startswith(
        (
            "HTTP ",
            "ModelTimeoutError:",
            "ModelConnectionError:",
            "ReadTimeout:",
            "ConnectError:",
            "ValidationError:",
            "UnexpectedModelBehavior:",
            "JSONDecodeError:",
            "模型调用超时",
            "供应商工具格式错误",
            "供应商响应格式错误",
        )
    ):
        return _PATH.sub("[REDACTED_PATH]", str(redact_dialogue(message)))[:300]
    status = _STATUS.search(value)
    if status is not None:
        return (
            f"供应商返回 HTTP {status.group(1)}（请检查内容审核、授权、参数或服务状态）"
        )
    choices = (
        (
            ("连接超时/中断", '"platform_failure": "network"'),
            "供应商连接超时/中断，有限重试后暂停",
        ),
        (("内容审核拒答",), "供应商内容审核拒答"),
        (("响应格式错误",), "供应商响应格式错误或使用量不完整"),
        (
            ("本地配置", "本地请求", "最终发送门"),
            "SDK 本地配置、请求钩子或未识别传输故障",
        ),
        (("provider_retry_deadline", "本回合时限"), "供应商重试达到本回合时限"),
    )
    for markers, summary in choices:
        if _matches(value, markers):
            return summary
    return "供应商调用失败，使用量未确认；请查看日志审计"


def _message(value: str) -> str:
    text = value.removeprefix("UNACCOUNTED_USAGE; ")
    try:
        data = json.loads(text)
    except ValueError:
        return text
    if isinstance(data, dict):
        return str(data.get("message", ""))
    return ""


def _matches(value: str, markers: tuple[str, ...]) -> bool:
    return any(marker in value for marker in markers)


def bid_failure(journal: showmatch.Journal) -> str | None:
    """竞叫未进 canonical 时读取原 sidecar 的最后一次错误。"""
    for record in reversed(journal.records):
        if record.type == "BidCallAudited":
            return _bid_error(record)
    return None


def _bid_error(record: showmatch.Record) -> str | None:
    payload = showmatch.thaw_json(record.payload)
    if not isinstance(payload, dict):
        return None
    call = payload.get("call")
    if not isinstance(call, dict) or call.get("error") is None:
        return None
    return classify_failure(str(call.get("error")))
