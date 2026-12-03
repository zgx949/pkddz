"""T24 裁判 HTTP 路由；认证/真实存储投影/可信控制与时间轴的组装层。"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import JsonValue, TypeAdapter
from starlette.responses import JSONResponse, Response

from pkddz.engine import GameState
from pkddz.server.director.referee_auth import RefereeAuthenticator, local_peer
from pkddz.server.director.referee_backups import BackupAuthority
from pkddz.server.director.referee_files import _HASH, _read, directory, read_audio
from pkddz.server.director.referee_models import (
    LocalResources,
    Overrides,
    RefereeAuth,
    RefereeError,
    RefereeResources,
    ResourceId,
)
from pkddz.server.director.referee_quarantine import OverrideQuarantine
from pkddz.server.director.referee_store import (
    game_state,
    games,
    referee_view,
    tracks,
)
from pkddz.server.director.referee_timeline import RefereeTimeline
from pkddz.server.http.ws import SyncHub
from pkddz.server.media_registry import MediaRegistry, _validate_envelope
from pkddz.store import redact

_JSON = TypeAdapter(JsonValue)
type Cursor = Annotated[int, Query(ge=0)]


class RefereeApi:
    """显式依赖的 HTTP 适配；不拥有比赛锁、预算或 T25 编译实现。"""

    def __init__(
        self,
        resources: RefereeResources,
        local: LocalResources,
        auth: RefereeAuth,
        hub: SyncHub,
    ) -> None:
        """保存启动者注入的可信资源，输出统一脱敏。"""
        self._resources = resources
        self._local = local
        registry = local.media_registry
        if registry is None:
            registry = MediaRegistry(local.audio, local.audio_hashes)
        self._media = registry
        self._secrets = (auth.token, *auth.secrets)
        self._hub = hub
        self._timeline = RefereeTimeline(
            resources.timeline,
            local.overrides,
            OverrideQuarantine(local.uncertain_games),
            BackupAuthority(auth.token),
        )

    def _response(self, value: object) -> JSONResponse:
        clean = redact(_JSON.validate_python(value), secrets=self._secrets)
        return JSONResponse(clean)

    async def list_tracks(self) -> JSONResponse:
        """GET /referee/tracks：可信赛道列表与真实已完成进度。"""
        return self._response(tracks(self._resources))

    async def list_games(
        self, request: Request, track_id: ResourceId | None = None
    ) -> JSONResponse:
        """GET /referee/games：按可选赛道过滤，状态来自真实事件。"""
        _single_query(request, "track_id")
        return self._response(games(self._resources, track_id))

    async def view(self, game_id: ResourceId) -> JSONResponse:
        """GET /referee/games/{id}：真实 fold 与裁判专属白名单出口。"""
        state = game_state(self._resources.database, game_id)
        return self._response(referee_view(self._resources, state))

    async def events(
        self, request: Request, game_id: ResourceId, from_seq: Cursor = 0
    ) -> JSONResponse:
        """GET events：from_seq 包含边界，负数/非整数由 HTTP 边界拒绝。"""
        _single_query(request, "from_seq")
        state = game_state(self._resources.database, game_id)
        records = [event.model_dump(mode="json") for event in state.events[from_seq:]]
        return self._response(records)

    async def suspend(self, game_id: ResourceId) -> JSONResponse:
        """POST suspend：委托同一真实引擎/预算锁边界，幂等性由控制方保证。"""
        return await self._control(game_id, "suspend")

    async def resume(self, game_id: ResourceId) -> JSONResponse:
        """POST resume：恢复原回合，不在 HTTP 层自造时钟/预算。"""
        return await self._control(game_id, "resume")

    async def _control(
        self, game_id: str, action: Literal["suspend", "resume"]
    ) -> JSONResponse:
        previous = game_state(self._resources.database, game_id)
        await self._hub.observe(previous)
        control = self._resources.control
        if control is None:
            raise RefereeError(503, "Game control unavailable")
        state = await control(game_id, action)
        state = self._check_control(game_id, state)
        await self._hub.publish_committed(state)
        return self._response(referee_view(self._resources, state))

    def _check_control(self, game_id: str, state: GameState) -> GameState:
        persisted = game_state(self._resources.database, game_id)
        if persisted.events[: len(state.events)] != state.events:
            raise RefereeError(503, "Invalid trusted game control result")
        return persisted

    async def timeline(self, game_id: ResourceId) -> JSONResponse:
        """GET timeline：仅使用已挂载真实编译器，不生成示例替身。"""
        self._timeline.check(game_id)
        game_state(self._resources.database, game_id)
        return self._response(await self._timeline.read(game_id))

    async def overrides(self, game_id: ResourceId, document: Overrides) -> JSONResponse:
        """PUT overrides：验证真实 event_seq，只保存覆盖文件并返回新 rev。"""
        self._timeline.check(game_id)
        state = game_state(self._resources.database, game_id)
        self._check_edits(state, document)
        result = await self._timeline.save(game_id, document)
        return self._response(result)

    def _check_edits(self, state: GameState, document: Overrides) -> None:
        sequences = {event.seq for event in state.events}
        if any(edit.event_seq not in sequences for edit in document.edits):
            raise RefereeError(422, "Override event not found")

    async def audio(self, request: Request, audio_hash: str) -> Response:
        """本机匿名媒体入口仅开放白名单 WAV，不继承或赋予裁判权限。"""
        if request.client is None or not local_peer(request.client.host):
            raise RefereeError(403, "Audio requires loopback")
        content = read_audio(self._local.audio, audio_hash, self._media.hashes)
        return Response(content, media_type="audio/wav")

    async def envelope(self, request: Request, audio_hash: str) -> Response:
        """本机匿名包络入口，与 WAV 使用同一实例白名单及安全目录读取。"""
        if request.client is None or not local_peer(request.client.host):
            raise RefereeError(403, "Audio requires loopback")
        if _HASH.fullmatch(audio_hash) is None or audio_hash not in self._media.hashes:
            raise RefereeError(404, "Audio not found")
        try:
            with directory(self._local.audio) as descriptor:
                content = _read(descriptor, f"{audio_hash}.env.json")
        except OSError as error:
            raise RefereeError(404, "Audio not found") from error
        try:
            _validate_envelope(content)
        except ValueError as error:
            raise RefereeError(503, "Resource unavailable") from error
        return Response(content, media_type="application/json")


def create_referee_router(api: RefereeApi, auth: RefereeAuthenticator) -> APIRouter:
    """构造全部 05 §4.2 裁判路由；媒体入口单独组装本机限制。"""
    router = APIRouter(prefix="/referee", dependencies=[Depends(auth.require)])
    router.add_api_route("/tracks", api.list_tracks, methods=["GET"])
    router.add_api_route("/games", api.list_games, methods=["GET"])
    router.add_api_route("/games/{game_id}", api.view, methods=["GET"])
    router.add_api_route("/games/{game_id}/events", api.events, methods=["GET"])
    router.add_api_route("/games/{game_id}/suspend", api.suspend, methods=["POST"])
    router.add_api_route("/games/{game_id}/resume", api.resume, methods=["POST"])
    router.add_api_route("/games/{game_id}/timeline", api.timeline, methods=["GET"])
    router.add_api_route("/games/{game_id}/overrides", api.overrides, methods=["PUT"])
    return router


def _single_query(request: Request, name: str) -> None:
    if len(request.query_params.getlist(name)) > 1:
        raise RefereeError(422, "Duplicate query parameter")
