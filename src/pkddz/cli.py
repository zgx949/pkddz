"""命令行入口：pkddz dealset / run / stats / export / serve。

各子命令在对应任务中实现（见 docs/04-implementation-plan.md）。
"""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path
from typing import Annotated

import typer

from pkddz import __version__
from pkddz._serve_cli import ServeCommand, serve_command
from pkddz._stats_cli import (
    DEFAULT_BOOTSTRAP,
    StatsCommand,
    StatsFormat,
    StatsRequest,
    show_stats,
)
from pkddz.tournament import canonical_bytes, create_dealset, dealset_id, run_file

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
def run(
    track: Annotated[Path | None, typer.Argument(help="05 §6.2 赛道 YAML。")] = None,
    database: Annotated[Path | None, typer.Option(help="SQLite 文件。")] = None,
    data_root: Annotated[
        Path, typer.Option(envvar="PKDDZ_DATA_ROOT", help="引用及运行数据根目录。")
    ] = Path(),
) -> None:
    """运行真实赛事；默认库位于数据根下 data/pkddz.sqlite3，可断点续跑。"""
    if track is None:
        typer.echo("请提供赛道配置（T-15）：pkddz run <track.yaml>", err=True)
        raise typer.Exit(code=2)
    if database is None:
        database = data_root / "data/pkddz.sqlite3"
    try:
        result = asyncio.run(run_file(track, database, data_root))
    except (ValueError, OSError, sqlite3.Error) as error:
        # 校验错误/供应商错误可能携带原始参数；CLI 只回显固定说明。
        typer.echo("赛道启动失败：配置、持久化或驱动状态无效，请检查输入。", err=True)
        raise typer.Exit(code=1) from error
    typer.echo(
        f"完成 {result.completed} 局，跳过 {result.skipped} 局，"
        f"未完成 {result.unfinished} 局；SQLite: {database}"
    )
    if result.halt is not None:
        typer.echo(f"停止开新局：{result.halt}", err=True)
        raise typer.Exit(code=1)


@app.command(cls=StatsCommand)
def stats(  # noqa: PLR0913 Typer声明式CLI七选项，立即封装StatsRequest（Q-023）
    track: Annotated[str, typer.Argument(help="赛道 ID。")],
    *,
    compare_with: Annotated[
        str | None, typer.Option(help="仅比较双方完整牌组。 ")
    ] = None,
    seed: Annotated[
        int, typer.Option(help="牌组 bootstrap 固定整数种子。 ")
    ] = DEFAULT_BOOTSTRAP.seed,
    resamples: Annotated[
        int,
        typer.Option(
            min=DEFAULT_BOOTSTRAP.resamples, help="牌组 bootstrap 次数，至少 5000。"
        ),
    ] = DEFAULT_BOOTSTRAP.resamples,
    database: Annotated[
        Path | None, typer.Option(help="现有 SQLite 文件，只读。 ")
    ] = None,
    data_root: Annotated[
        Path, typer.Option(envvar="PKDDZ_DATA_ROOT", help="运行数据根目录。 ")
    ] = Path(),
    output_format: Annotated[
        StatsFormat, typer.Option("--format", help="输出格式。 ")
    ] = StatsFormat.MARKDOWN,
) -> None:
    """输出完整六轮座正式榜单；默认读取数据根下 data/pkddz.sqlite3。"""
    show_stats(
        StatsRequest(
            track,
            compare_with,
            seed,
            resamples,
            database,
            data_root,
            output_format,
        )
    )


@app.command()
def export() -> None:
    """导出 JSONL（T-08）。"""
    _todo("T-08")


@app.command()
def serve(
    manifest: Annotated[Path, typer.Argument(help="可信服务启动清单（YAML/JSON）。")],
    *,
    referee_token_file: Annotated[
        Path | None, typer.Option(help="仅含裁判凭证的本地文件。")
    ] = None,
    referee_token_env: Annotated[
        str | None, typer.Option(help="读取裁判凭证的显式环境变量名。")
    ] = None,
    port: Annotated[
        int | None, typer.Option(min=1, max=65535, help="覆盖清单端口。")
    ] = None,
    start_games: Annotated[
        bool, typer.Option("--start-games", help="显式启动清单中指定的 DEALT 对局。")
    ] = False,
) -> None:
    """显式启动单进程本机服务，不自动开局或加载模型。"""
    serve_command(
        ServeCommand(manifest, referee_token_file, referee_token_env, port, start_games)
    )


if __name__ == "__main__":
    app()
