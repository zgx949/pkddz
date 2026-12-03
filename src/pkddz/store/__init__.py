"""SQLite 持久化与 JSONL 导出。"""

from pkddz.store.audit.export_jsonl import ExportAgent, ExportContext, export_jsonl
from pkddz.store.calls import (
    LlmCallQuery,
    append_llm_call,
    read_llm_call_page,
    read_llm_calls,
)
from pkddz.store.db import SCHEMA_VERSION, migrate, open_database, transaction
from pkddz.store.games import create_game, list_games, read_game, update_game_cache
from pkddz.store.models import (
    ActionRequest,
    GameCache,
    GameRecord,
    JsonObject,
    LlmCall,
    SchemaVersionError,
    StoreError,
)
from pkddz.store.repo import append_events, read_action_request, read_events
from pkddz.store.security import credentials as credentials
from pkddz.store.security.dialogue_redact import redact_dialogue
from pkddz.store.security.redact import REDACTED, redact

__all__ = [
    "REDACTED",
    "SCHEMA_VERSION",
    "ActionRequest",
    "ExportAgent",
    "ExportContext",
    "GameCache",
    "GameRecord",
    "JsonObject",
    "LlmCall",
    "SchemaVersionError",
    "StoreError",
    "append_events",
    "append_llm_call",
    "create_game",
    "export_jsonl",
    "list_games",
    "migrate",
    "open_database",
    "read_action_request",
    "read_events",
    "read_game",
    "read_llm_calls",
    "redact",
    "transaction",
    "update_game_cache",
]

from pkddz.store import showmatch
from pkddz.store.audit import showmatch_audit

__all__ += ["showmatch", "showmatch_audit"]
__all__ += ["LlmCallQuery", "read_llm_call_page", "redact_dialogue"]
