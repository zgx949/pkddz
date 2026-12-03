"""Domain layout keeps implementation leaves in one home and stable entries real."""

import itertools
from pathlib import Path

import pytest

from pkddz.show import showmatch
from pkddz.show.showmatch.showmatch import (
    PlayPosition,
    ShowmatchCompileInput,
    ShowmatchTimeline,
    compile_showmatch_timeline,
)

SRC = Path(__file__).resolve().parents[1] / "src" / "pkddz"

MOVED_MODULES = {
    "agents/audit": ("agent_cost", "agent_errors", "agent_logging", "agent_messages"),
    "agents/bidding": ("bid_models", "bid_prompts", "bid_schema", "bid_tools"),
    "agents/bots": ("bid_bots",),
    "agents/llm": (
        "gateway_profile",
        "gateway_tools",
        "provider_target",
        "pydantic_anthropic_usage",
        "pydantic_errors",
        "pydantic_messages",
        "pydantic_models",
        "pydantic_provider",
        "pydantic_usage",
        "sdk_config",
    ),
    "agents/mcp": ("mcp_access", "mcp_json", "mcp_transport"),
    "agents/performance": ("banter", "bot_banter", "personas"),
    "agents/runtime": (
        "agent_calls",
        "agent_clock",
        "agent_execution",
        "agent_fallback",
        "agent_retry",
        "agent_submission",
        "agent_types",
        "base",
    ),
    "agents/tooling": (
        "schema_export",
        "schema_results",
        "tool_accounts",
        "tool_boundary",
        "tool_input",
        "tool_models",
        "tool_queries",
        "tool_runtime",
        "tools",
    ),
    "engine/bidding": (
        "bid_events",
        "bid_game",
        "bid_observation",
        "bid_reducer",
        "bid_state",
    ),
    "engine/play": ("game", "game_context", "game_events", "game_rules", "game_store"),
    "server/arena": (
        "arena_admission",
        "arena_api",
        "arena_config",
        "arena_dealing",
        "arena_facts",
        "arena_session",
        "arena_show",
        "arena_status",
    ),
    "server/audit": (
        "agent_log_view",
        "agent_logs",
        "arena_audit_api",
        "arena_audit_games",
        "arena_audit_models",
    ),
    "server/bootstrap": (
        "serve_args",
        "serve_config",
        "serve_hooks",
        "serve_lifespan",
        "serve_player",
        "serve_static",
        "tts_config",
    ),
    "server/budget": (
        "arena_budget",
        "arena_cost",
        "arena_ledger_file",
        "arena_settlement",
    ),
    "server/director": (
        "referee_api",
        "referee_auth",
        "referee_backups",
        "referee_events",
        "referee_files",
        "referee_models",
        "referee_quarantine",
        "referee_store",
        "referee_timeline",
    ),
    "server/http": ("local_api", "player_api", "ws", "ws_models", "ws_transport"),
    "server/providers": (
        "arena_provider",
        "arena_settings_api",
        "gateway_config",
        "gateway_provider",
        "provider_failure",
        "provider_models",
        "provider_settings",
        "provider_storage",
        "roster_admission",
    ),
    "server/roles": (
        "seat_roles",
        "seat_roles_bot",
        "seat_roles_service",
        "seat_roles_store",
    ),
    "server/runtime": (
        "public_banter",
        "runtime_control",
        "runtime_driver",
        "runtime_lifecycle",
        "runtime_registry",
    ),
    "server/showmatch": (
        "showmatch_audit",
        "showmatch_bridge",
        "showmatch_config",
        "showmatch_history",
        "showmatch_models",
        "showmatch_source",
    ),
    "server/showmatch/live": (
        "showmatch_api",
        "showmatch_assembly",
        "showmatch_control",
        "showmatch_driver",
        "showmatch_provider",
        "showmatch_runtime",
        "showmatch_session",
    ),
    "show/compile": (
        "_models",
        "_overlay",
        "_payloads",
        "_plan",
        "_render",
        "_snapshot",
        "_speech",
        "_speech_plan",
    ),
    "show/showmatch": (
        "showmatch",
        "showmatch_bid",
        "showmatch_models",
        "showmatch_projection",
    ),
    "store/audit": ("audit", "export_jsonl", "showmatch_audit"),
    "store/security": ("credentials", "dialogue_redact", "redact"),
    "tts/providers": (
        "macos_say",
        "seed3_http",
        "seed3_pcm",
        "seed3_provider",
        "seed3_transport",
        "wav_import",
        "wav_layout",
    ),
}


def _entries(item):
    directory, names = item
    return [(directory, name) for name in names]


@pytest.mark.parametrize(
    ("directory", "name"),
    list(itertools.chain.from_iterable(map(_entries, MOVED_MODULES.items()))),
)
def test_implementation_has_one_home(directory, name):
    target = SRC / directory
    assert (target / (name + ".py")).is_file()
    assert (target / "__init__.py").is_file()
    assert not (SRC / directory.split("/")[0] / (name + ".py")).exists()


@pytest.mark.parametrize(
    ("package", "names"),
    [
        ("agents", {"__init__", "sdk", "mcp_server"}),
        ("engine", {"__init__", "budget", "events", "observation", "state"}),
        (
            "server",
            {
                "__init__",
                "app",
                "media_registry",
                "offline_render_io",
                "recording_io",
                "serve",
                "show_source",
            },
        ),
        (
            "show",
            {
                "__init__",
                "drama",
                "export",
                "offline_render",
                "overrides",
                "recording_check",
                "timeline",
            },
        ),
        ("store", {"__init__", "calls", "db", "games", "models", "repo", "showmatch"}),
        (
            "tts",
            {"__init__", "announcement", "audio", "base", "cache", "speech_request"},
        ),
    ],
)
def test_only_stable_entries_remain_at_roots(package, names):
    assert {path.stem for path in (SRC / package).glob("*.py")} == names


def test_showmatch_same_name_module_interface_keeps_real_objects():
    assert showmatch.compile_showmatch_timeline is compile_showmatch_timeline
    assert showmatch.PlayPosition is PlayPosition
    assert showmatch.ShowmatchCompileInput is ShowmatchCompileInput
    assert showmatch.ShowmatchTimeline is ShowmatchTimeline
