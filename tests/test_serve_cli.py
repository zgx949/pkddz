"""显式 CLI 五参数与冷依赖转交边界，不打开任何用户服务。"""

import ast
import sys
from importlib.metadata import PackageNotFoundError
from pathlib import Path

import pytest
from typer.testing import CliRunner

from pkddz import _serve_cli
from pkddz.cli import app


@pytest.mark.parametrize(
    "options",
    [[], ["--referee-token-env", "C_TOKEN", "--referee-token-file", "token.txt"]],
)
def test_credential_source_exactly_one(options):
    result = CliRunner().invoke(app, ["serve", "serve.json", *options])
    assert result.exit_code == 2
    assert "裁判凭证来源" in result.output


@pytest.mark.parametrize("missing", ["fastapi", "uvicorn", "mcp"])
def test_missing_optional_distribution_is_static_exit_two(monkeypatch, missing):
    def distribution(name):
        if name == missing:
            raise PackageNotFoundError(name)
        return object()

    monkeypatch.setattr(_serve_cli, "distribution", distribution)
    result = CliRunner().invoke(
        app, ["serve", "serve.json", "--referee-token-env", "C_TOKEN"]
    )
    assert result.exit_code == 2
    assert "请安装可选依赖：server 与 llm extra。" in result.output
    assert missing not in result.output


@pytest.mark.parametrize("source", ["file", "env"])
def test_exec_exact_pid_transfer_argv_never_contains_token(monkeypatch, source):
    observed = []

    def execv(executable, argv):
        observed.append((executable, argv))
        raise OSError("synthetic exec boundary")

    monkeypatch.setattr(_serve_cli.os, "execv", execv)
    monkeypatch.setenv("C_SYNTHETIC_TOKEN", "synthetic-secret-never-in-argv")
    options = ["--referee-token-file", "token.txt"]
    if source == "env":
        options = ["--referee-token-env", "C_SYNTHETIC_TOKEN"]
    result = CliRunner().invoke(
        app, ["serve", "serve.json", *options, "--port", "8123", "--start-games"]
    )
    assert result.exit_code == 1
    assert observed == [
        (
            sys.executable,
            [
                sys.executable,
                "-m",
                "pkddz.server.serve",
                "serve.json",
                *options,
                "--port",
                "8123",
                "--start-games",
            ],
        )
    ]
    assert "synthetic-secret" not in result.output
    assert "synthetic-secret" not in str(observed)


def test_cli_helper_imports_only_stdlib_and_typer_and_exact_five_args():
    helper = ast.parse(Path(_serve_cli.__file__).read_text())
    imports = [node for node in ast.walk(helper) if isinstance(node, ast.ImportFrom)]
    assert all(not node.module.startswith("pkddz") for node in imports)
    cli = ast.parse(Path("src/pkddz/cli.py").read_text())
    serve = next(
        node
        for node in cli.body
        if isinstance(node, ast.FunctionDef) and node.name == "serve"
    )
    assert len(serve.args.args) + len(serve.args.kwonlyargs) == 5
