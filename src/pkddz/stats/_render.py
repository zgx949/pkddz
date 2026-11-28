"""stats 层以相同数值记录渲染 Markdown、CSV、舞台 JSON；不写文件。"""

import csv
import json
from dataclasses import asdict
from io import StringIO

from pydantic import JsonValue, TypeAdapter

from pkddz.stats._models import AgentScore, Scoreboard
from pkddz.store import JsonObject

_OBJECT = TypeAdapter(JsonObject)


def render_json(board: Scoreboard) -> str:
    """返回稳定 JSON 文本，保留 null、诊断和 bootstrap 参数，不舍入数值。"""
    data = _json_object({**asdict(board), "rows": _records(board)})
    return json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def render_csv(board: Scoreboard) -> str:
    """返回 UTF-8 CSV；每个数据单元格都是完整 JSON 值，表头为字段名。

    先用 CSV 解出单元格，再用 JSON 解码；字符串始终带 JSON 引号，
    所以字符串 null、空串及 None 分别是 `"null"`、`""` 和 `null`。
    """
    records = _records(board)
    if not records:
        return ""
    output = StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=list(records[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(_text_record(record) for record in records)
    return output.getvalue()


def render_markdown(board: Scoreboard) -> str:
    """返回 Markdown 榜单；数据单元格先编码 JSON，再转义 Markdown。

    回读时按物理 LF 拆行并还原 Markdown 的反斜杠转义，再以 JSON 解码单元格；
    与 CSV 的值和类型相同，null 明确表示未知，不舍入统计值。
    """
    records = _records(board)
    lines = [f"# {_escape(board.track_id)}", ""]
    if records:
        fields = tuple(records[0])
        lines.append(_table_line(fields))
        lines.append(_table_line(tuple("---" for _ in fields)))
        lines.extend(
            _table_line(tuple(_text_record(record).values())) for record in records
        )
    return "\n".join(lines) + "\n"


def _records(board: Scoreboard) -> list[JsonObject]:
    return [_record(row, board) for row in board.rows]


def _record(row: AgentScore, board: Scoreboard) -> JsonObject:
    confidence = None
    if row.confidence is not None:
        confidence = asdict(row.confidence)
    return _json_object(
        {
            "track_id": board.track_id,
            "compare_with": board.compare_with,
            "agent_id": row.agent_id,
            "total_score": row.total_score,
            "games": row.games,
            "mean_score": row.mean_score,
            "landlord_wins": row.landlord.wins,
            "landlord_games": row.landlord.games,
            "landlord_win_rate": row.landlord.rate,
            "farmers": tuple(asdict(rate) for rate in row.farmers),
            "completed_deals": row.completed_deals,
            "forfeits": row.forfeits,
            "decisions": row.decisions,
            "average_decision_ms": row.average_decision_ms,
            "recorded_calls": row.usage.calls,
            "recorded_input_tokens": row.usage.input_tokens,
            "recorded_output_tokens": row.usage.output_tokens,
            "recorded_cost_usd": row.usage.cost_usd,
            "accounting_complete": row.usage.complete,
            "exact_cost_usd": row.usage.exact_cost_usd,
            "confidence": confidence,
            "included_deals": board.included_deals,
            "bootstrap": asdict(board.bootstrap),
            "diagnostics": tuple(asdict(item) for item in board.diagnostics),
        }
    )


def _json_object(value: object) -> JsonObject:
    return _OBJECT.validate_json(json.dumps(value, ensure_ascii=False, allow_nan=False))


def _text_record(record: JsonObject) -> dict[str, str]:
    return {key: _cell(value) for key, value in record.items()}


def _cell(value: JsonValue) -> str:
    # FR-STAT-05：所有类型统一 JSON 编码，不能混用裸字符串和 JSON null。
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _table_line(values: tuple[str, ...]) -> str:
    return "| " + " | ".join(_escape(value) for value in values) + " |"


def _escape(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace("|", "\\|")
        .replace("\n", "\\n")
        .replace("\r", "\\r")
    )
