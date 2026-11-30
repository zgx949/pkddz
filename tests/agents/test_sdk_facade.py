"""最小opt-in入口身份、静态导出及独立解释器零副作用检查。"""

import ast
import asyncio
import importlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = (
    "SDKHTTP",
    "GatewayProfile",
    "SDKConfig",
    "SDKError",
    "create_anthropic_provider",
    "create_deepseek_provider",
    "create_gateway_provider",
    "create_gemini_provider",
    "create_openai_provider",
    "gateway_tools",
    "protocol_tools",
)
SOURCES = (
    ("SDKHTTP", "sdk_http"),
    ("SDKConfig", "sdk_config"),
    ("SDKError", "sdk_json"),
    ("GatewayProfile", "gateway_profile"),
    ("create_gateway_provider", "gateway_factory"),
    ("gateway_tools", "gateway_tools"),
    ("protocol_tools", "gateway_tools"),
    ("create_openai_provider", "openai_agent"),
    ("create_anthropic_provider", "anthropic_agent"),
    ("create_deepseek_provider", "deepseek_agent"),
    ("create_gemini_provider", "gemini_agent"),
)


def test_exact_facade_exports_and_leaf_identity():
    sdk = importlib.import_module("pkddz.agents.sdk")
    assert sdk.__all__ == list(PUBLIC)
    assert {name for name in vars(sdk) if not name.startswith("_")} == set(PUBLIC)
    for name, leaf in SOURCES:
        module = importlib.import_module("pkddz.agents." + leaf)
        assert getattr(sdk, name) is getattr(module, name)


def test_provider_classes_and_internal_leaves_not_exposed():
    sdk = importlib.import_module("pkddz.agents.sdk")
    for name in (
        "OpenAIProvider",
        "AnthropicProvider",
        "GeminiProvider",
        "DeepSeekProvider",
        "sdk_capture",
        "sdk_transport",
        "sdk_request_guard",
        "sdk_cancellation",
    ):
        assert not hasattr(sdk, name)
    assert not hasattr(sdk, "__getattr__")


def test_facade_only_has_static_imports_and_export_list():
    tree = ast.parse((ROOT / "src/pkddz/agents/sdk.py").read_text())
    assert isinstance(tree.body[0], ast.Expr)
    assert isinstance(tree.body[-1], ast.Assign)
    assert ast.literal_eval(tree.body[-1].value) == list(PUBLIC)
    assert all(isinstance(node, ast.ImportFrom) for node in tree.body[1:-1])


def test_sdk_http_only_declares_transport_binding_public():
    module = importlib.import_module("pkddz.agents.sdk_http")
    assert module.__all__ == ["SDKHTTP"]
    assert module.SDKHTTP.__module__ == "pkddz.agents.sdk_http"
    assert callable(module.SDKHTTP.live) and callable(module.SDKHTTP.offline)
    assert callable(module.SDKHTTP.from_transport)


async def _probe(mode):
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        str(ROOT / "tests/agents/sdk_import_probe.py"),
        mode,
        cwd=ROOT,
        env={"PYTHONPATH": str(ROOT / "src"), "PYTHONDONTWRITEBYTECODE": "1"},
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    output, error = await process.communicate()
    assert process.returncode == 0, output.decode() + error.decode()
    return json.loads(output)


async def test_plain_root_cold_import_without_all_optional_extras():
    assert await _probe("root") == {"root_imported": True, "optional_modules_loaded": 0}


async def test_facade_cold_import_constructs_no_client_or_io():
    assert await _probe("facade") == {
        "http_client_constructions": 0,
        "network_attempts": 0,
        "file_writes": 0,
    }
