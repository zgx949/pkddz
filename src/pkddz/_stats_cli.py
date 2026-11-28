"""stats 命令的 IO 边界：一致性只读 SQLite 快照、纯统计及格式选择。"""

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import typer
from typer._click import Context
from typer.core import TyperCommand
from typer.exceptions import TyperException

from pkddz.stats import (
    BootstrapConfig,
    GameSnapshot,
    Scoreboard,
    StatsError,
    build_scoreboard,
    render_csv,
    render_json,
    render_markdown,
    snapshot_game,
)
from pkddz.store import (
    SCHEMA_VERSION,
    list_games,
    read_events,
    read_llm_calls,
)

DEFAULT_BOOTSTRAP = BootstrapConfig()


class StatsFormat(StrEnum):
    """CLI 的三个纯渲染选项，不改变核心输出内容。"""

    MARKDOWN = "markdown"
    CSV = "csv"
    JSON = "json"


class StatsCommand(TyperCommand):
    """仅统计命令隐藏参数解析错误中的原输入，保留 exit 2 和帮助用法。"""

    def parse_args(self, ctx: Context, args: list[str]) -> list[str]:
        """解析已声明选项；失败只返回固定说明，不回显输入或数据库路径。"""
        try:
            return super().parse_args(ctx, args)
        except TyperException as error:
            if isinstance(error, (typer.Abort, typer.Exit)):
                raise
            raise typer.BadParameter("统计参数无效，请检查 stats --help。") from error


@dataclass(frozen=True)
class StatsRequest:
    """立即封装 CLI 七个声明参数；路径和重采样默认值在边界内归一化。"""

    track: str
    compare_with: str | None
    seed: int
    resamples: int
    database: Path | None
    data_root: Path
    output_format: StatsFormat

    @property
    def database_path(self) -> Path:
        """复用 run 的数据根及默认库位置；显式数据库选项优先。"""
        if self.database is None:
            return self.data_root / "data/pkddz.sqlite3"
        return self.database

    @property
    def bootstrap(self) -> BootstrapConfig:
        """使用已批准核心配置校验并承载固定种子和次数。"""
        return BootstrapConfig(self.seed, self.resamples)


def show_stats(request: StatsRequest) -> None:
    """读取现有库并准确输出所选格式；输入/库错误固定说明、exit 1。"""
    try:
        board = _load_scoreboard(request)
        render = {
            StatsFormat.MARKDOWN: render_markdown,
            StatsFormat.CSV: render_csv,
            StatsFormat.JSON: render_json,
        }[request.output_format]
        output = render(board)
    except (ValueError, OSError, sqlite3.Error, IndexError) as error:
        # 损坏表结构可能使 store 的 Row 字段访问失败，也不能暴露原始行/路径。
        typer.echo("统计失败：数据库、赛道或持久化事实无效，请检查输入。", err=True)
        raise typer.Exit(code=1) from error
    typer.echo(output, nl=False)


def _load_scoreboard(request: StatsRequest) -> Scoreboard:
    # mode=ro 从连接建立起拒绝写入和创建，不调用会迁移库的 open_database。
    uri = request.database_path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        connection.execute("BEGIN")
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version != SCHEMA_VERSION:
            raise StatsError("统计需要当前版本的既有数据库")
        games = _snapshots(connection, {request.track, request.compare_with})
        return build_scoreboard(
            games,
            request.track,
            compare_with=request.compare_with,
            bootstrap=request.bootstrap,
        )


def _snapshots(
    connection: sqlite3.Connection, tracks: set[str | None]
) -> tuple[GameSnapshot, ...]:
    # FR-STAT-02：读所有状态，保留未完成局及其矛盾证据供核心检查。
    games = [game for game in list_games(connection) if game.track_id in tracks]
    return tuple(
        snapshot_game(
            game, read_events(connection, game.id), read_llm_calls(connection, game.id)
        )
        for game in games
    )
