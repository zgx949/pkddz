"""server 层固定 roster 的两阶段 Provider，复用原 BaseAgent/SDK/费用门。"""

import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal, Protocol

from pkddz.agents import (
    AgentIdentity,
    AuditConfig,
    BaseAgent,
    LocalFallback,
    ModelSettings,
    PlayerBoundary,
    Provider,
    ProviderRequest,
    ProviderResponse,
    SubmissionBinding,
    TokenPrice,
    Unpriced,
    bid_prompts,
    bid_schema,
    bid_tools,
    export_openai_tools,
    prompts,
    sdk,
)
from pkddz.core import RulesConfig
from pkddz.engine import Seat, build_observation
from pkddz.server.arena.arena_session import ArenaSession
from pkddz.server.providers.arena_provider import BudgetedProvider
from pkddz.server.providers.gateway_config import (
    GATEWAY_KINDS,
    PROTOCOLS,
    gateway_params,
)
from pkddz.server.providers.gateway_provider import GatewayModels, UnpricedProvider
from pkddz.server.providers.provider_settings import ProviderSelection
from pkddz.server.roles.seat_roles_bot import BotProvider
from pkddz.server.roles.seat_roles_service import performance, prompt
from pkddz.server.roles.seat_roles_store import read_snapshot
from pkddz.server.runtime.runtime_registry import GameRuntime
from pkddz.server.showmatch.live.showmatch_runtime import ShowmatchGame
from pkddz.server.showmatch.showmatch_audit import BidAuditSink, PlayAuditSink
from pkddz.store import JsonObject


class OwnedProvider(Protocol):
    """本装配拥有的 SDK 公开资源，不把任意外部 Provider 当自有。"""

    async def complete(self, request: ProviderRequest) -> ProviderResponse:
        """执行唯一 SDK 尝试。"""
        ...

    async def aclose(self) -> None:
        """在途请求已结束后关闭自建 SDK。"""
        ...


@dataclass
class ProviderCleanup:
    """可重试关闭见证；SDK client 提前 closed 不能丢失 inner 归属。"""

    close: Callable[[], Awaitable[None]]
    inner: Callable[[], Awaitable[None]] | None
    retry_inner: bool = False
    complete: bool = False

    async def aclose(self) -> None:
        """只有实际 await 成功才确认释放，取消等待者保留原 Task。"""
        if self.complete:
            return
        if self.retry_inner and self.inner is not None:
            await self.inner()
            self.retry_inner = False
        try:
            await self.close()
        except BaseException:
            self.retry_inner = self.inner is not None
            raise
        self.complete = True


class ShowmatchProviders:
    """每物理席 bid 和每 engine 席 play 各有独立固定历史/SDKSession。"""

    def __init__(self, arena: ArenaSession, utc: Callable[[], str]) -> None:
        """只借同一个 ledger；凭据仅取显式 Arena 已选来源。"""
        self.arena, self.utc = arena, utc
        self.games: dict[str, ShowmatchGame] = {}
        self.bid_sinks: dict[tuple[str, int], BidAuditSink] = {}
        self.play_sinks: list[PlayAuditSink] = []
        self.cleanups: list[ProviderCleanup] = []
        self.closed = False
        self.close_task: asyncio.Task[None] | None = None
        self.secrets: tuple[str, ...] = ()
        self.selections: dict[str, dict[str, ProviderSelection]] = {}
        self.gateway = GatewayModels(arena.config.gateway, arena.ledger)
        self.secrets = arena.provider_settings.secrets()

    def register(self, game: ShowmatchGame) -> None:
        """新局只登记一次；重发和桥接不重置资源或费用。"""
        if self.closed or game.game_id in self.games:
            raise ValueError("Showmatch provider ownership conflict")
        self.games[game.game_id] = game
        self.selections[game.game_id] = self.arena.provider_settings.snapshot()
        self.secrets = (*self.secrets, *self.arena.provider_settings.secrets())

    def blocked(self) -> bool:
        """公开 ledger 投影为 None 即全局封锁，不读内部可变字典。"""
        return self.arena.ledger.spending_blocked

    def pending(self) -> bool:
        """保留所有未完成审计，不因换决策或换阶段清空。"""
        if not self.arena.ledger.limit_enabled:
            return False
        return any(sink.pending for sink in self.bid_sinks.values()) or any(
            sink.pending for sink in self.play_sinks
        )

    def bid_agent(
        self, game: ShowmatchGame, boundary: bid_tools.BidPlayerBoundary
    ) -> BaseAgent:
        """模型席才建 BaseAgent；Bot 的真实工具由独立本地策略驱动。"""
        seat = boundary.binding.seat
        if seat in game.agents:
            return game.agents[seat]
        roster = game.bid.state.header.roster[seat]
        if roster.actor_kind != "model" or roster.model_id is None:
            raise ValueError("非模型竞叫席")
        identity = AgentIdentity(
            game.game_id, Seat(seat), roster.participant_id, roster.model_id
        )
        sink = BidAuditSink(game, self.arena.ledger, seat)
        self.bid_sinks[game.game_id, seat] = sink
        price = self.price(roster.provider, game.game_id)
        provider = self._model(identity, "bid-v1", sink.on_reserved, roster.provider)
        audit = AuditConfig(
            self.arena.registry.database.connection,
            identity,
            price,
            self.utc,
            self.secrets,
            sink,
        )
        settings = ModelSettings(
            self.params(roster.provider),
            self.tools(roster.provider, "bid-v1"),
            bid_prompts.bid_initial_messages(
                boundary.observation(),
                persona_seat=self.persona_seat(seat),
                role=performance(
                    read_snapshot(self.arena.registry.database.path, game.game_id), seat
                ),
                names=game.banter.names,
            ),
            SubmissionBinding("submit_bid", "decision_id"),
            public_context=lambda: self.bid_context(game),
            fallback=LocalFallback(RulesConfig()),
        )
        agent = BaseAgent(provider, boundary, audit, settings)
        game.agents[seat] = agent
        return agent

    def play_agent(
        self, runtime: GameRuntime, seat: Seat, boundary: PlayerBoundary
    ) -> BaseAgent | None:
        """供唯一原 RuntimeController 工厂；真实身份与原牌同时轮转。"""
        game = self.games.get(runtime.engine.game_id)
        if game is None:
            return None
        state = game.bid.state
        if state.engine_to_physical is None:
            raise ValueError("尚未锁定映射")
        roster = state.header.roster[state.engine_to_physical[int(seat)]]
        model_id = roster.provider
        if roster.model_id is not None:
            model_id = roster.model_id
        identity = AgentIdentity(game.game_id, seat, roster.participant_id, model_id)
        rules = play_rules(runtime)
        price: TokenPrice | Unpriced = TokenPrice(Decimal(0), Decimal(0), Decimal(0))
        provider: Provider = BotProvider(
            roster.provider,
            rules,
            self.persona_seat(state.engine_to_physical[int(seat)]),
            role=performance(
                read_snapshot(runtime.database.path, game.game_id),
                state.engine_to_physical[int(seat)],
                custom_only=True,
            ),
        )
        if roster.actor_kind == "model":
            price = self.price(roster.provider, game.game_id)
            provider = self._model(identity, "play-v1", None, roster.provider)
        sink = PlayAuditSink(
            runtime.database.connection, self.arena.ledger, game.game_id
        )
        self.play_sinks.append(sink)
        audit = AuditConfig(
            runtime.database.connection, identity, price, self.utc, self.secrets, sink
        )
        return BaseAgent(
            provider,
            boundary,
            audit,
            self._play_settings(runtime, seat, rules, roster.provider),
        )

    def _model(
        self,
        identity: AgentIdentity,
        profile: Literal["play-v1", "bid-v1"],
        hook: Callable[[ProviderRequest], None] | None,
        kind: str,
    ) -> Provider:
        config = self.arena.config
        if kind in GATEWAY_KINDS:
            checked = self.gateway.config(
                identity, kind, profile, self.selections[identity.game_id][kind]
            )
            gateway = sdk.create_gateway_provider(checked)
            self._own(gateway)
            return UnpricedProvider(gateway, self.arena.ledger, identity.game_id, hook)
        checked = sdk.SDKConfig(
            identity,
            self.params(),
            config.api_key_env,
            Decimal("1000"),
            self.price("deepseek", identity.game_id),
            1000,
            tool_profile=profile,
            budget_limit_enabled=lambda: self.arena.ledger.limit_enabled,
            base_url=self.selections[identity.game_id][kind].base_url,
            api_key=self.selections[identity.game_id][kind].api_key,
        )
        provider = sdk.create_deepseek_provider(checked)
        self._own(provider)
        if isinstance(checked.price, Unpriced):
            return UnpricedProvider(provider, self.arena.ledger, identity.game_id, hook)
        return BudgetedProvider(
            provider,
            self.arena.ledger,
            identity.game_id,
            self.deepseek_price(),
            on_reserved=hook,
        )

    def _own(self, provider: OwnedProvider) -> None:
        self.cleanups.append(ProviderCleanup(provider.aclose, None))

    def _play_settings(
        self, runtime: GameRuntime, seat: Seat, rules: RulesConfig, kind: str
    ) -> ModelSettings:
        turn = runtime.turn_runtime()
        budget = turn.budget.snapshot()
        observation = build_observation(runtime.engine.state, seat, budget=budget)
        rendered = prompts.load_prompts().render(
            observation,
            context=prompts.PromptContext(
                runtime.engine.game_id, turn.turn_id, seat, rules, budget
            ),
        )
        state = self.games[runtime.engine.game_id].bid.state
        history, mapping = state.records, state.engine_to_physical
        public = [
            record.typed_payload().model_dump(
                mode="json",
                include={"decision_id", "deal_attempt", "physical_seat", "action"},
            )
            for record in history
            if record.type == "BidActionAccepted"
        ]
        content = (
            rendered.system
            + prompt(
                read_snapshot(runtime.database.path, runtime.engine.game_id),
                self.play_persona_seat(runtime, seat),
            )
            + "\\n公开竞叫历史："
            + json.dumps(public, ensure_ascii=False)
        )
        return ModelSettings(
            self.params(kind),
            self.tools(kind, "play-v1"),
            ({"role": "system", "content": content},),
            public_context=lambda: self.play_context(runtime, mapping),
            fallback=LocalFallback(rules),
        )

    def bid_context(self, game: ShowmatchGame) -> tuple[JsonObject, ...]:
        """Only accepted public bid actions, with empty speech, enter memory."""
        if not self.arena.config.personas_enabled:
            return ()
        return game.banter.bidding(game.owner.journal.records)

    def play_context(
        self, runtime: GameRuntime, mapping: tuple[int, int, int] | None
    ) -> tuple[JsonObject, ...]:
        """Keep physical identities across the bid-to-engine rotation."""
        if not self.arena.config.personas_enabled:
            return ()
        game = self.games[runtime.engine.game_id]
        if mapping is None:
            raise ValueError("尚未锁定映射")
        game.banter.bidding(game.owner.journal.records)
        return game.banter.playing(runtime.engine.state.events, mapping)

    def params(self, kind: str = "deepseek") -> JsonObject:
        """原可信输出上限，不接受模型传入资源参数。"""
        if kind in GATEWAY_KINDS:
            return gateway_params(kind, self.arena.config.max_tokens)
        return {"max_output_tokens": self.arena.config.max_tokens}

    def tools(
        self, kind: str, profile: Literal["play-v1", "bid-v1"]
    ) -> tuple[JsonObject, ...]:
        """每家原生工具包装，同一冻结输入schema与工具运行时。"""
        if kind in GATEWAY_KINDS:
            return tuple(sdk.protocol_tools(PROTOCOLS[kind], profile))
        if profile == "bid-v1":
            return tuple(bid_schema.export_bid_openai_tools())
        return tuple(export_openai_tools())

    def persona_seat(self, seat: int) -> int | None:
        """Both stages use the same physical voice identity."""
        if self.arena.config.personas_enabled:
            return seat
        return None

    def play_persona_seat(self, runtime: GameRuntime, seat: Seat) -> int | None:
        """Resolve locked rotation without leaking any private bid history."""
        mapping = self.games[runtime.engine.game_id].bid.state.engine_to_physical
        if mapping is None:
            raise ValueError("尚未锁定映射")
        return self.persona_seat(mapping[int(seat)])

    def price(
        self, kind: str = "deepseek", game_id: str | None = None
    ) -> TokenPrice | Unpriced:
        """未定价网关不沿用DeepSeek费率。"""
        if kind in GATEWAY_KINDS:
            return Unpriced()
        selection = self.arena.provider_settings.current["deepseek"]
        if game_id is not None:
            selection = self.selections[game_id]["deepseek"]
        if not selection.priced:
            return Unpriced()
        return self.deepseek_price()

    def deepseek_price(self) -> TokenPrice:
        """沿用 Arena 最高费率，不改变费率或费用算法。"""
        config = self.arena.config
        return TokenPrice(
            config.input_price_per_m_usd,
            config.output_price_per_m_usd,
            config.input_price_per_m_usd,
        )

    async def aclose(self) -> None:
        """写者和 controller 已排干后关闭自有 SDK；等待者取消可重试。"""
        self.closed = True
        task = self.close_task
        if task is None or (
            task.done() and (task.cancelled() or task.exception() is not None)
        ):
            self.close_task = asyncio.create_task(self._close_owned())
        task = self.close_task
        if task is None:
            raise RuntimeError("缺少SDK关闭任务")
        await asyncio.shield(task)

    async def _close_owned(self) -> None:
        for cleanup in self.cleanups:
            await cleanup.aclose()


def play_rules(runtime: GameRuntime) -> RulesConfig:
    """Read the unchanged canonical rules; role choices never enter this conversion."""
    return RulesConfig(**runtime.engine.state.created.payload.rules_config.model_dump())
