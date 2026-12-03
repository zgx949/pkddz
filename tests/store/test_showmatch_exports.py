"""store 根保留旧出口顺序与对象身份，追加 S1 和只读监控接口。"""

import sys
from types import ModuleType

import pytest
from test_showmatch import record
from test_showmatch_audit import call

from pkddz import store

OLD_EXPORTS = (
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
)
NEW_EXPORTS = ("showmatch", "showmatch_audit")
NEW_LEAVES = {
    "showmatch": "pkddz.store.showmatch",
    "showmatch_audit": "pkddz.store.audit.showmatch_audit",
}
READ_EXPORTS = ("LlmCallQuery", "read_llm_call_page", "redact_dialogue")
OLD_LEAVES = (
    "pkddz.store.calls",
    "pkddz.store.db",
    "pkddz.store.audit.export_jsonl",
    "pkddz.store.games",
    "pkddz.store.models",
    "pkddz.store.security.redact",
    "pkddz.store.repo",
)


def test_store_export_delta_and_original_objects():
    assert tuple(store.__all__) == (*OLD_EXPORTS, *NEW_EXPORTS, *READ_EXPORTS)
    assert len(store.__all__) == len(set(store.__all__))
    for name in OLD_EXPORTS:
        assert_original_object(name)


def assert_original_object(name):
    assert any(
        getattr(store, name) is vars(sys.modules[leaf]).get(name) for leaf in OLD_LEAVES
    )


@pytest.mark.parametrize("name", READ_EXPORTS)
def test_readonly_monitor_exports_are_original_leaf_objects(name):
    leaves = ("pkddz.store.calls", "pkddz.store.security.dialogue_redact")
    assert any(
        getattr(store, name) is vars(sys.modules[leaf]).get(name) for leaf in leaves
    )


@pytest.mark.parametrize("name", NEW_EXPORTS)
def test_store_exports_real_submodules_without_flattening(name):
    module = getattr(store, name)
    assert isinstance(module, ModuleType)
    assert module is sys.modules[NEW_LEAVES[name]]
    added_names = set(module.__all__) - set(OLD_EXPORTS)
    assert not added_names.intersection(vars(store))
    assert not hasattr(store, "_AuditedPayload")


def test_store_root_modules_persist_audit_and_restart_readonly(tmp_path):
    owner = store.showmatch.create_showmatch_journal(tmp_path / "journal", record())
    sink = store.showmatch_audit.ShowmatchAuditSink(owner, lambda: 0)
    seq = sink.append_call(call(), ("explicit-secret",))
    assert sink.append_call(call(), ("explicit-secret",)) == seq == 1
    owner.close()
    before = owner.path.read_bytes()
    journal = store.showmatch.read_showmatch_journal(owner.path)
    restarted = store.showmatch_audit.ShowmatchAuditSink(journal, lambda: 0)
    assert len(restarted.read_calls("store-s1")) == 1
    with pytest.raises(store.StoreError, match="history_readonly"):
        restarted.append_call(call(), ("explicit-secret",))
    assert owner.path.read_bytes() == before
