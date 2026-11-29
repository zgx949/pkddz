"""基础 CLI 的纯启动边界：不导入 server 或任何可选服务依赖。"""

import os
import sys
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path

import typer


@dataclass(frozen=True)
class ServeCommand:
    """仅含公开命令参数；凭证明文从不进入参数列表。"""

    manifest: Path
    referee_token_file: Path | None
    referee_token_env: str | None
    port: int | None
    start_games: bool


def serve_command(command: ServeCommand) -> None:
    """互斥校验及元数据检查后 exec 替换 PID；缺 extra 静态退出 2。"""
    if (command.referee_token_file is None) == (command.referee_token_env is None):
        typer.echo("请明确选择一个裁判凭证来源：文件或环境变量名。", err=True)
        raise typer.Exit(code=2)
    try:
        for name in ("fastapi", "uvicorn", "mcp"):
            distribution(name)
    except PackageNotFoundError as error:
        typer.echo("请安装可选依赖：server 与 llm extra。", err=True)
        raise typer.Exit(code=2) from error
    arguments = [sys.executable, "-m", "pkddz.server.serve", str(command.manifest)]
    _options(arguments, command)
    try:
        os.execv(sys.executable, arguments)  # noqa: S606 固定解释器，无shell/凭证（Q-027）
    except OSError as error:
        typer.echo("服务启动失败。", err=True)
        raise typer.Exit(code=1) from error


def _options(arguments: list[str], command: ServeCommand) -> None:
    if command.referee_token_file is not None:
        arguments.extend(("--referee-token-file", str(command.referee_token_file)))
    if command.referee_token_env is not None:
        arguments.extend(("--referee-token-env", command.referee_token_env))
    if command.port is not None:
        arguments.extend(("--port", str(command.port)))
    if command.start_games:
        arguments.append("--start-games")
