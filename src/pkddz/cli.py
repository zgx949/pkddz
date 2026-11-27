"""命令行入口：pkddz dealset / run / stats / export / serve。

各子命令在对应任务中实现（见 docs/04-implementation-plan.md）。
"""

from __future__ import annotations

import typer

from pkddz import __version__

app = typer.Typer(help="AI 斗地主 3D 擂台", no_args_is_help=True)


def _todo(task: str) -> None:
    typer.echo(f"尚未实现（{task}）", err=True)
    raise typer.Exit(code=2)


@app.command()
def version() -> None:
    """显示版本号。"""
    typer.echo(__version__)


@app.command()
def dealset() -> None:
    """生成牌组集（T-13）。"""
    _todo("T-13")


@app.command()
def run() -> None:
    """运行赛道（T-15）。"""
    _todo("T-15")


@app.command()
def stats() -> None:
    """输出榜单（T-16）。"""
    _todo("T-16")


@app.command()
def export() -> None:
    """导出 JSONL（T-08）。"""
    _todo("T-08")


@app.command()
def serve() -> None:
    """启动服务（T-22 / T-24）。"""
    _todo("T-22/T-24")


if __name__ == "__main__":
    app()
