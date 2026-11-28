"""命令行入口：pkddz dealset / run / stats / export / serve。

各子命令在对应任务中实现（见 docs/04-implementation-plan.md）。
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from pkddz import __version__
from pkddz.tournament import canonical_bytes, create_dealset, dealset_id

app = typer.Typer(help="AI 斗地主 3D 擂台", no_args_is_help=True)
dealset_app = typer.Typer(help="生成牌组集（T-13）。", no_args_is_help=True)
app.add_typer(dealset_app, name="dealset")


def _todo(task: str) -> None:
    typer.echo(f"尚未实现（{task}）", err=True)
    raise typer.Exit(code=2)


@app.command()
def version() -> None:
    """显示版本号。"""
    typer.echo(__version__)


@dealset_app.command("create")
def create_dealset_file(
    seed: Annotated[str, typer.Option(help="字符串主种子。")],
    count: Annotated[int, typer.Option(min=1, help="牌组数量，至少为 1。")],
    out_dir: Annotated[Path, typer.Option(help="牌组集输出目录。")] = Path(
        "data/dealsets"
    ),
) -> None:
    """生成规范 JSON 文件，并输出内容 ID 与路径（FR-TOUR-01、Q-008）。"""
    ds = create_dealset(seed, count)
    identifier = dealset_id(ds)
    output_path = out_dir / f"{identifier}.json"
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(canonical_bytes(ds))
    except OSError as error:
        typer.echo(f"无法写入牌组集：{error}", err=True)
        raise typer.Exit(code=1) from error
    typer.echo(f"{identifier} {output_path}")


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
