"""Arena 同席 Provider 组装；本地 Bot 和受硬预算保护的官方 DeepSeek。"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from pydantic import TypeAdapter

from pkddz.agents import (
    AgentIdentity,
    AuditConfig,
    BaseAgent,
    ModelSettings,
    Observation,
    PlayerBoundary,
    Provider,
    ProviderRequest,
    ProviderResponse,
    RetryableProviderError,
    TokenPrice,
    ToolInvocation,
    Unpriced,
    Usage,
    banter,
    bot_banter,
    export_openai_tools,
    greedy_bot,
    personas,
    prompts,
    provider_deadline_expired,
    random_bot,
    sdk,
)
from pkddz.core import RulesConfig, classify, legal_moves, parse
from pkddz.engine import Seat, build_observation
from pkddz.server.arena_config import ArenaConfig, Players
from pkddz.server.arena_cost import ArenaBudgetError, ArenaLedger
from pkddz.server.gateway_config import GATEWAY_KINDS, MODELS, PROTOCOLS, gateway_params
from pkddz.server.gateway_provider import GatewayModels, UnpricedProvider
from pkddz.server.public_banter import PublicBanter
from pkddz.server.runtime_registry import GameRuntime
from pkddz.store import JsonObject

_JSON = TypeAdapter(JsonObject)
type _Close = Callable[[], Awaitable[None]]


class _OwnedProvider(Protocol):
    async def complete(self, request: ProviderRequest) -> ProviderResponse: ...
    async def aclose(self) -> None: ...


@dataclass
class _OwnedCleanup:
    close_sdk: _Close
    close_inner: _Close | None
    complete: bool = False
    retry_inner: bool = False

    async def aclose(self) -> None:
        """只以实际 await 成功确认清理；SDK 提前 closed 不丢失 inner 所有权。"""
        if self.complete:
            return
        if self.retry_inner and self.close_inner is not None:
            await self.close_inner()
            self.retry_inner = False
        try:
            await self.close_sdk()
        except BaseException:
            self.retry_inner = self.close_inner is not None
            raise
        self.complete = True


class BotProvider:
    """只消费本玩家公开 Observation；不接收 runtime、引擎或全知状态。"""

    def __init__(
        self, kind: str, rules: RulesConfig, persona_seat: int | None = None
    ) -> None:
        """策略及公开规则由可信本地装配指定。"""
        self.kind = kind
        self.rules = rules
        self.persona_seat = persona_seat

    async def complete(self, request: ProviderRequest) -> ProviderResponse:
        """返回原生 submit_action 工具调用，由原 BaseAgent/窄桥执行及审计。"""
        await asyncio.sleep(0)
        observation = _observation(request)
        previous = None
        if not observation.must_lead and observation.last_move is not None:
            previous = classify(parse(observation.last_move.text), self.rules)
        moves = tuple(legal_moves(parse(observation.my_hand), previous, self.rules))
        decision = greedy_bot(moves)
        if self.kind == "random_bot":
            decision = random_bot(moves)
        return ProviderResponse(
            calls=(
                ToolInvocation(
                    request.attempt_id,
                    "submit_action",
                    {
                        "cards": decision.text,
                        "taunt": None,
                        **bot_banter.bot_drama(
                            classify(parse(decision.text), self.rules),
                            observation,
                            self.persona_seat,
                            banter.request_taunts(request.messages),
                        ),
                    },
                ),
            ),
            usage=Usage(0, 0),
            raw={"provider": self.kind},
        )


class BudgetedProvider:
    """包裹单次 SDK 尝试，三席与所有显式重试共用同一持久化 ledger。"""

    def __init__(
        self,
        provider: _OwnedProvider,
        ledger: ArenaLedger,
        game_id: str,
        price: TokenPrice,
        *,
        on_reserved: Callable[[ProviderRequest], None] | None = None,
    ) -> None:
        """只有可信组装可以注入单局身份与最高费率。"""
        self.provider = provider
        self.ledger = ledger
        self.game_id = game_id
        self.price = price
        self.on_reserved = on_reserved

    async def complete(self, request: ProviderRequest) -> ProviderResponse:
        """先落盘再发送；可重试平台失败按最坏费用结算后交原代理有限重试。"""
        if not self.ledger.limit_enabled:
            return await self._unlimited(request)
        self.ledger.reserve(self.game_id, request.attempt_id)
        try:
            if self.on_reserved is not None:
                self.on_reserved(request)
            response = await self.provider.complete(request)
            if response.usage is None:
                self.ledger.uncertain()
                return response
            self._require_bounds(response.usage)
            self.ledger.settle(
                self.game_id, request.attempt_id, self.price.cost(response.usage)
            )
            return response
        except RetryableProviderError as error:
            self._settle_retryable(request, error)
            raise
        except asyncio.CancelledError:
            if provider_deadline_expired():
                self.ledger.settle_conservative(self.game_id, request.attempt_id)
            else:
                self.ledger.uncertain()
            raise
        except BaseException:
            self.ledger.uncertain()
            raise

    async def _unlimited(self, request: ProviderRequest) -> ProviderResponse:
        self.ledger.start_unlimited(self.game_id, request.attempt_id)
        amount = Decimal(0)
        try:
            if self.on_reserved is not None:
                self.on_reserved(request)
            response = await self.provider.complete(request)
            if response.usage is not None:
                amount = self.price.cost(response.usage)
            return response
        except RetryableProviderError as error:
            if error.usage is not None:
                amount = self.price.cost(error.usage)
            raise
        finally:
            self.ledger.finish_unlimited(self.game_id, request.attempt_id, amount)

    def _settle_retryable(
        self, request: ProviderRequest, error: RetryableProviderError
    ) -> None:
        try:
            if error.usage is None:
                self.ledger.settle_conservative(self.game_id, request.attempt_id)
                return
            self._require_bounds(error.usage)
            self.ledger.settle(
                self.game_id, request.attempt_id, self.price.cost(error.usage)
            )
        except BaseException:
            self.ledger.uncertain()
            raise

    def _require_bounds(self, usage: Usage) -> None:
        if not self.ledger.limit_enabled:
            return
        config = self.ledger.config
        if (
            usage.input_tokens > config.context_tokens
            or usage.output_tokens > config.max_tokens
        ):
            raise ArenaBudgetError("Arena usage exceeds trusted model bounds")


class ConfiguredProviders:
    """显式 Arena owner；不关闭注入的任意外部 Provider 或借用 transport。"""

    def __init__(
        self,
        _config: ArenaConfig,
        ledger: ArenaLedger,
        utc: Callable[[], str],
        key: str | None,
    ) -> None:
        """启动只保存可信资源；首个真实模型席才创建 SDK HTTP。"""
        self.ledger = ledger
        self.utc = utc
        self.key = key
        self.gateway = GatewayModels(_config.gateway, ledger)
        self.configured_players = ["greedy_bot", "random_bot"]
        if key is not None:
            self.configured_players.append("deepseek")
        self.configured_players.extend(self.gateway.credentials.keys)
        self.games: dict[str, Players] = {}
        self.banter: dict[str, PublicBanter] = {}
        self.owned: list[_OwnedProvider] = []
        self._cleanups: list[_OwnedCleanup] = []
        self.closed = False
        self._close_task: asyncio.Task[None] | None = None

    @property
    def config(self) -> ArenaConfig:
        """与在线预算共享配置；已创建的SDK由共享ledger继续硬控费。"""
        return self.ledger.config

    def configure(self, game_id: str, players: Players) -> None:
        """新局配置一次后禁止换席；缺 key 时只允许显式纯 Bot。"""
        if self.closed or game_id in self.games:
            raise ValueError("Arena provider ownership conflict")
        if "deepseek" in players and self.key is None:
            raise ValueError("DeepSeek unavailable")
        if any(kind not in self.configured_players for kind in players):
            raise ValueError("选手尚未配置")
        self.games[game_id] = players
        self.banter[game_id] = PublicBanter()

    def agent(
        self, runtime: GameRuntime, seat: Seat, boundary: PlayerBoundary
    ) -> BaseAgent:
        """固定同局同席及原始连接/窄桥，原 RuntimeController 唯一驱动。"""
        game_id = runtime.engine.game_id
        kind = self.games[game_id][int(seat)]
        model_id: str = kind
        if kind == "deepseek":
            model_id = self.config.model_id
        if kind in GATEWAY_KINDS:
            model_id = MODELS[kind]
        identity = AgentIdentity(game_id, seat, f"arena-{int(seat)}-{kind}", model_id)
        rules = RulesConfig(
            **runtime.engine.state.created.payload.rules_config.model_dump()
        )
        price: TokenPrice | Unpriced = TokenPrice(Decimal(0), Decimal(0), Decimal(0))
        provider: Provider = BotProvider(kind, rules, self.persona_seat(int(seat)))
        if kind == "deepseek":
            price = _price(self.config)
            provider = self._deepseek(identity, price)
        if kind in GATEWAY_KINDS:
            price = Unpriced()
            provider = self._gateway(identity, kind)
        audit = AuditConfig(
            runtime.database.connection,
            identity,
            price,
            self.utc,
            self._secrets(),
            on_failure=self.ledger.uncertain,
        )
        return BaseAgent(
            provider, boundary, audit, self._settings(runtime, seat, rules, kind)
        )

    def _gateway(self, identity: AgentIdentity, kind: str) -> Provider:
        config = self.gateway.config(identity, kind, "play-v1")
        provider = sdk.create_gateway_provider(config)
        self.owned.append(provider)
        close_inner = None
        if provider.http.owned:
            close_inner = provider.http.transport.inner.aclose
        self._cleanups.append(_OwnedCleanup(provider.aclose, close_inner))
        return UnpricedProvider(provider, self.ledger, identity.game_id, None)

    def _deepseek(self, identity: AgentIdentity, price: TokenPrice) -> Provider:
        config = sdk.SDKConfig(
            identity,
            {"max_output_tokens": self.config.max_tokens},
            self.config.api_key_env,
            Decimal("1000"),
            price,
            1000,
            budget_limit_enabled=lambda: self.ledger.limit_enabled,
        )
        provider = sdk.create_deepseek_provider(config)
        self.owned.append(provider)
        close_inner = None
        if provider.http.owned:
            close_inner = provider.http.transport.inner.aclose
        self._cleanups.append(_OwnedCleanup(provider.aclose, close_inner))
        return BudgetedProvider(provider, self.ledger, identity.game_id, price)

    def _settings(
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
        params: JsonObject = {"max_output_tokens": self.config.max_tokens}
        tools = export_openai_tools()
        if kind in GATEWAY_KINDS:
            params = gateway_params(kind, self.config.max_tokens)
            tools = sdk.protocol_tools(PROTOCOLS[kind], "play-v1")
        return ModelSettings(
            params,
            tuple(tools),
            (
                {
                    "role": "system",
                    "content": rendered.system
                    + personas.persona_prompt(self.persona_seat(int(seat))),
                },
            ),
            public_context=lambda: self.public_context(runtime),
        )

    def public_context(self, runtime: GameRuntime) -> tuple[JsonObject, ...]:
        """Refresh accepted public utterances once per decision, including bots."""
        if not self.config.personas_enabled:
            return ()
        return self.banter[runtime.engine.game_id].playing(runtime.engine.state.events)

    def persona_seat(self, seat: int) -> int | None:
        """Trusted configuration can disable all performance prompting."""
        if self.config.personas_enabled:
            return seat
        return None

    def _secrets(self) -> tuple[str, ...]:
        keys = self.gateway.credentials.secrets()
        if self.key is None:
            return keys
        return (self.key, *keys)

    async def aclose(self) -> None:
        """controller 已终止全部任务后关闭自有 SDK；取消可重试。"""
        self.closed = True
        if self._close_task is None or _cleanup_failed(self._close_task):
            self._close_task = asyncio.create_task(self._close_owned())
        await asyncio.shield(self._close_task)

    async def _close_owned(self) -> None:
        """真实清理拥有独立 Task；取消等待者不取消已进入的 inner.aclose。"""
        for cleanup in self._cleanups:
            await cleanup.aclose()


def _cleanup_failed(task: asyncio.Task[None]) -> bool:
    return task.done() and (task.cancelled() or task.exception() is not None)


def _observation(request: ProviderRequest) -> Observation:
    for message in reversed(request.messages):
        if "observation" in message:
            return Observation.model_validate(
                _JSON.validate_python(message["observation"])
            )
    raise ValueError("Arena bot requires public observation")


def _price(config: ArenaConfig) -> TokenPrice:
    return TokenPrice(
        config.input_price_per_m_usd,
        config.output_price_per_m_usd,
        config.input_price_per_m_usd,
    )
