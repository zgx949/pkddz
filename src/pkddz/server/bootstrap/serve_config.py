"""server 显式可信清单：严格值模型、重复键拒绝与监听前资源验证。"""

import json
import os
import sqlite3
import stat
import wave
from collections.abc import Mapping
from contextlib import closing
from pathlib import Path
from typing import Annotated, Literal, Self, override

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    ValidationInfo,
    field_validator,
    model_validator,
)
from yaml.nodes import MappingNode

from pkddz.server.arena.arena_config import ArenaConfig
from pkddz.server.arena.arena_show import TimelineSpeech, arena_presentations
from pkddz.server.bootstrap.serve_static import validate_dist
from pkddz.server.bootstrap.tts_config import TTSConfig
from pkddz.server.director.referee_models import ResourceId
from pkddz.server.showmatch.showmatch_config import ShowmatchConfig
from pkddz.server.showmatch.showmatch_history import (
    validate_presentations as showmatch_presentations,
)
from pkddz.show import SeatPresentation
from pkddz.store import SCHEMA_VERSION, list_games
from pkddz.tts import MacOSSayProvider, TTSProvider, WavImportProvider

type Seats = Annotated[tuple[SeatPresentation, ...], Field(min_length=3, max_length=3)]
type Timeout = Annotated[float, Field(strict=True, gt=0)]
type AudioHash = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class _Input(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class ServeTrack(_Input):
    """仅含可公开展示字段，不接受模型配置或供应商密钥。"""

    id: ResourceId
    name: str


class GameSeats(_Input):
    """显式一局三席覆盖；重复局标识由外层拒绝。"""

    game_id: ResourceId
    seats: Seats

    @field_validator("seats")
    @classmethod
    def complete(
        cls, value: tuple[SeatPresentation, ...]
    ) -> tuple[SeatPresentation, ...]:
        """要求精确唯一覆盖席位 0/1/2。"""
        return _complete_seats(value)


class SeatConfig(_Input):
    """显式默认三席加逐局覆盖，或完整逐局三席声明。"""

    default: Seats | None = None
    games: tuple[GameSeats, ...] = ()

    @field_validator("default")
    @classmethod
    def complete(
        cls, value: tuple[SeatPresentation, ...] | None
    ) -> tuple[SeatPresentation, ...] | None:
        """默认配置存在时也必须完整唯一。"""
        if value is not None:
            return _complete_seats(value)
        return value

    @model_validator(mode="after")
    def unique(self) -> Self:
        """拒重复局覆盖和没有任何展示声明的配置。"""
        _unique(tuple(game.game_id for game in self.games))
        if self.default is None and not self.games:
            raise ValueError("Explicit seat presentations required")
        return self

    def for_game(
        self, game_id: str, seat_map: Mapping[str, str] | None = None
    ) -> tuple[SeatPresentation, ...]:
        """优先显式逐局配置，其次持久 Arena 身份，最后清单默认席位。"""
        for game in self.games:
            if game.game_id == game_id:
                return game.seats
        if seat_map is not None:
            dynamic = arena_presentations(game_id, seat_map)
            if dynamic is not None:
                return dynamic
        if self.default is None:
            raise ValueError("Missing game presentations")
        return self.default


class Recording(_Input):
    """精确台词/音色到已有 WAV 的映射。"""

    text: Annotated[str, Field(min_length=1)]
    voice: str
    wav_path: Path

    @field_validator("wav_path")
    @classmethod
    def relative(cls, value: Path, info: ValidationInfo) -> Path:
        """所有嵌套路径同样以清单所在目录解析。"""
        return _relative(value, info)


class WavImport(_Input):
    """仅选择已有本地录音；不自动生成缺失映射。"""

    mode: Literal["wav_import"]
    recordings: tuple[Recording, ...]

    @model_validator(mode="after")
    def unique(self) -> Self:
        """相同台词和音色仅能指定一个源录音。"""
        _unique(tuple((item.text, item.voice) for item in self.recordings))
        return self


class MacOSSay(_Input):
    """须明确选择本地系统 say，不读取云配置。"""

    mode: Literal["macos_say"]


class ServeManifest(_Input):
    """冻结的显式启动输入；模型验证不监听网络或推进对局。"""

    host: Literal["127.0.0.1", "::1", "localhost"] = "127.0.0.1"
    port: Annotated[StrictInt, Field(ge=1, le=65535)]
    database: Path
    web_dist: Path
    overrides_dir: Path
    audio_dir: Path
    tracks: Annotated[tuple[ServeTrack, ...], Field(min_length=1)]
    seats: SeatConfig
    tts: Annotated[WavImport | MacOSSay | TTSConfig, Field(discriminator="mode")]
    audio_hashes: tuple[AudioHash, ...] = ()
    start_dealt_games: tuple[ResourceId, ...] = ()
    shutdown_drain_timeout_s: Timeout = 5.0
    stop_timeout_s: Timeout = 5.0
    arena: ArenaConfig | None = None
    showmatch: ShowmatchConfig | None = None

    @field_validator("database", "web_dist", "overrides_dir", "audio_dir")
    @classmethod
    def relative(cls, value: Path, info: ValidationInfo) -> Path:
        """统一相对路径基点，保留末级链接供实际 fd 检查拒绝。"""
        return _relative(value, info)

    @model_validator(mode="after")
    def unique(self) -> Self:
        """资源目录标识与显式启动局列表不能重复。"""
        _unique(tuple(track.id for track in self.tracks))
        _unique(self.start_dealt_games)
        if (
            self.showmatch is not None
            and self.showmatch.enabled
            and (self.arena is None or not self.arena.enabled)
        ):
            raise ValueError("Showmatch requires enabled Arena")
        return self

    def provider(self) -> TTSProvider:
        """创建公开本地提供方，不发起合成或读取任何模型凭据。"""
        if isinstance(self.tts, TTSConfig):
            return self.tts.provider(self.audio_dir)
        if isinstance(self.tts, WavImport):
            recordings = {
                (row.text, row.voice): row.wav_path for row in self.tts.recordings
            }
            return WavImportProvider(self.audio_dir, recordings)
        return MacOSSayProvider(self.audio_dir)

    def speech(self, local: TTSProvider | None) -> TimelineSpeech:
        """显式逐局声明保留清单语音，Arena 历史与 live 共用本地缓存。"""
        provider = local
        if provider is None:
            provider = self.provider()
        if isinstance(self.tts, TTSConfig):
            local = provider
        static = tuple(game.game_id for game in self.seats.games)
        return TimelineSpeech(provider, local, self.audio_dir, static)

    def voice_map(self) -> Mapping[int, str] | None:
        """Cloud voices belong to physical seats across both game modes."""
        if isinstance(self.tts, TTSConfig):
            return self.tts.voices()
        return None


def _unique(values: tuple[object, ...]) -> None:
    if len(set(values)) != len(values):
        raise ValueError("Duplicate resource declaration")


def _complete_seats(
    value: tuple[SeatPresentation, ...],
) -> tuple[SeatPresentation, ...]:
    if {int(item.seat) for item in value} != {0, 1, 2}:
        raise ValueError("Three unique seats required")
    return value


def _relative(value: Path, info: ValidationInfo) -> Path:
    if value.is_absolute():
        return value
    if not isinstance(info.context, dict):
        raise ValueError("Manifest path context required")
    base = info.context.get("base")
    if not isinstance(base, Path):
        raise ValueError("Manifest path context required")
    return base / value


def _pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if not isinstance(key, str) or key in result:
            raise ValueError("Duplicate or non-string manifest key")
        result[key] = value
    return result


class _StrictLoader(yaml.SafeLoader):
    @override
    def construct_mapping(
        self, node: MappingNode, deep: bool = False
    ) -> dict[object, object]:
        self.flatten_mapping(node)
        result: dict[object, object] = {}
        result.update(_pairs(_yaml_pairs(self, node, deep=deep)))
        return result


def _yaml_pairs(
    loader: _StrictLoader, node: MappingNode, *, deep: bool
) -> list[tuple[str, object]]:
    pairs = []
    for key, value in node.value:
        pairs.append(
            (
                loader.construct_object(key, deep=deep),
                loader.construct_object(value, deep=deep),
            )
        )
    return pairs


def _invalid_number(value: str) -> None:
    del value
    raise ValueError("Non-finite manifest number")


def _load_yaml(raw: str) -> object:
    loader = _StrictLoader(raw)
    try:
        return loader.get_single_data()
    finally:
        loader.dispose()


def load_manifest(path: Path) -> ServeManifest:
    """严格加载 JSON/YAML；错误由 CLI 转固定文本，不回显清单输入。"""
    path = path.absolute()
    raw = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        document = json.loads(
            raw, object_pairs_hook=_pairs, parse_constant=_invalid_number
        )
    else:
        document = _load_yaml(raw)
    manifest = ServeManifest.model_validate(document, context={"base": path.parent})
    validate_resources(manifest)
    return manifest


def _regular_file(path: Path) -> int:
    source = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    metadata = os.fstat(source)
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
        os.close(source)
        raise ValueError("Expected regular single-link file")
    return source


def _validate_wav(recording: Recording) -> None:
    with (
        os.fdopen(_regular_file(recording.wav_path), "rb") as source,
        wave.open(source, "rb") as stream,
    ):
        frames = stream.getnframes()
        expected = frames * stream.getnchannels() * stream.getsampwidth()
        if frames <= 0 or len(stream.readframes(frames)) != expected:
            raise ValueError("Invalid recording")


def _validate_database(manifest: ServeManifest) -> None:
    os.close(_regular_file(manifest.database))
    uri = f"{manifest.database.absolute().as_uri()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        tables = connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        if version != SCHEMA_VERSION or not {
            "games",
            "events",
            "action_requests",
            "llm_calls",
        } <= {row[0] for row in tables}:
            raise ValueError("Current complete database required")
        games = list_games(connection)
        for game in games:
            if game.track_id == "arena-showmatch-v1" and manifest.showmatch is not None:
                showmatch_presentations(manifest.showmatch, game)
            else:
                manifest.seats.for_game(game.id, game.seat_map)
        declared = {game.game_id for game in manifest.seats.games}
        declared.update(manifest.start_dealt_games)
        if not declared <= {game.id for game in games}:
            raise ValueError("Declared game missing")


def validate_resources(manifest: ServeManifest) -> None:
    """网络监听前校验全部声明的目录、当前库和 WAV；不建库、不 mkdir。"""
    validate_dist(manifest.web_dist)
    if manifest.showmatch is not None and manifest.showmatch.enabled:
        descriptor = os.open(
            manifest.showmatch.journal_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        )
        os.close(descriptor)
    for path in (manifest.overrides_dir, manifest.audio_dir):
        descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        os.close(descriptor)
    if isinstance(manifest.tts, WavImport):
        for recording in manifest.tts.recordings:
            _validate_wav(recording)
    _validate_database(manifest)
