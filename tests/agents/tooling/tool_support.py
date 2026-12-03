"""T17 的真实 SQLite/GameEngine/T11 测试组装；时钟完全注入。"""

from dataclasses import asdict

from pkddz.agents.runtime.agent_clock import TurnRuntime
from pkddz.agents.tooling.tools import PlayerTools
from pkddz.core import RulesConfig
from pkddz.engine import (
    Budget,
    Dealt,
    ExecutionContext,
    GameCreated,
    GameEngine,
    Seat,
    TurnBudget,
    TurnStarted,
    TurnSuspended,
    apply,
    fold,
)
from pkddz.store import GameRecord, append_events, create_game, open_database

HANDS = (tuple(range(20)), tuple(range(20, 37)), tuple(range(37, 54)))


class Clock:
    """不读取真实时间的手动单调时钟。"""

    def __init__(self):
        """从零开始。"""
        self.value = 0

    def __call__(self):
        """返回整数毫秒。"""
        return self.value

    def advance(self, value):
        """手动推进测试时间。"""
        self.value += value


class Accounts:
    """测试组装层唯一回合账户和 T10 可信上下文。"""

    def __init__(self, clock, initial=None):
        """绑定同一假时钟。"""
        self.clock = clock
        self.accounts = {}
        self.runtimes = {}
        self.initial = initial
        self.fault = None

    def budget_for(self, state):
        """按真实回合选择唯一账户，回合关闭时建立下一回合账户。"""
        turn_id = 1
        if state.turn is not None:
            turn_id = state.turn.payload.turn_id
            if not state.turn_open:
                turn_id += 1
        if turn_id not in self.accounts:
            self.runtimes[turn_id] = TurnRuntime(turn_id, self.clock, self.initial)
            self.accounts[turn_id] = self.runtimes[turn_id].budget
        return self.accounts[turn_id]

    def context(self, state):
        """为真实引擎注入实时余额。"""
        budget = self.budget_for(state).snapshot()
        return ExecutionContext(
            ts="2026-11-28T00:00:00Z",
            game_clock_ms=self.clock(),
            deadline_ms=self.clock() + budget.time_left_ms,
            budget=budget,
            fault=self.fault,
            account=self.budget_for(state),
        )


def initial_events(hands=HANDS):
    return [_created(), _dealt(hands), _started()]


def _header():
    return {
        "game_id": "game",
        "ts": "2026-11-28T00:00:00Z",
        "game_clock_ms": 0,
    }


def _created():
    return GameCreated.model_validate(
        {
            **_header(),
            "type": "GameCreated",
            "seq": 0,
            "payload": {
                "deal_id": "deal",
                "dealset_id": "dealset",
                "perm_idx": 0,
                "seat_map": {"0": "agent0", "1": "agent1", "2": "agent2"},
                "rules_version": "r1",
                "rules_config": asdict(RulesConfig()),
                "prompt_version": "v1",
            },
        }
    )


def _dealt(hands):
    return Dealt.model_validate(
        {
            **_header(),
            "type": "Dealt",
            "seq": 1,
            "payload": {"hands": hands, "bottom": hands[0][-3:], "landlord_seat": 0},
        }
    )


def _started():
    return TurnStarted.model_validate(
        {
            **_header(),
            "type": "TurnStarted",
            "seq": 2,
            "payload": {
                "turn_id": 1,
                "seat": 0,
                "lead": True,
                "prev_move": None,
                "prev_seat": None,
                "deadline_ms": 120000,
                "budget": Budget(time_left_ms=120000, queries_left=16, submits_left=2),
            },
        }
    )


class Table:
    """一个独立真实数据库和三个可信玩家会话。"""

    def __init__(
        self, path, *, hands=HANDS, content_filter=None, initial=None, secrets=()
    ):
        """写入类型化初始事实并建立真实引擎。"""
        self.connection = open_database(path)
        self.clock = Clock()
        self.accounts = Accounts(self.clock, initial)
        create_game(
            self.connection,
            GameRecord(
                id="game",
                track_id="track",
                deal_id="deal",
                perm_idx=0,
                seat_map={"0": "agent0", "1": "agent1", "2": "agent2"},
            ),
        )
        events = initial_events(hands)
        fold(events)
        append_events(
            self.connection, "game", [event.model_dump(mode="json") for event in events]
        )
        self.engine = GameEngine(self.connection, "game", self.accounts.context)
        options = {"secrets": secrets}
        if content_filter is not None:
            options["content_filter"] = content_filter
        self.tools = PlayerTools(
            self.connection, self.engine, self.accounts.budget_for, **options
        )
        self.sessions = tuple(self.tools.session(seat) for seat in Seat)

    async def submit(self, seat, cards, request_id=None):
        """使用当前观测回合号提交。"""
        turn_id = self.engine.state.turn.payload.turn_id
        if request_id is None:
            request_id = f"submit-{turn_id}"
        return await self.sessions[seat].dispatch(
            "submit_action",
            {"turn_id": turn_id, "request_id": request_id, "cards": cards},
        )

    def close(self):
        """关闭真实数据库连接。"""
        self.connection.close()


def replace_turn_budget(table, budget):
    turn_id = table.engine.state.turn.payload.turn_id
    table.accounts.accounts[turn_id] = TurnBudget(table.clock, budget)


def perturb_hidden(hands, seat):
    others = [other for other in Seat if other != seat]
    first, second = others
    altered = list(hands)
    altered[first] = (hands[second][0], *hands[first][1:])
    altered[second] = (hands[first][0], *hands[second][1:])
    return tuple(altered)


def transition(table, model):
    state = table.engine.state
    payload = {"turn_id": state.turn.payload.turn_id}
    if model is TurnSuspended:
        payload.update(cause="provider_error", detail="synthetic platform outage")
    event = model.model_validate(
        {
            "game_id": "game",
            "seq": len(state.events),
            "type": model.__name__,
            "ts": "2026-11-28T00:00:00Z",
            "game_clock_ms": table.clock(),
            "payload": payload,
        }
    )
    updated = apply(state, event)
    append_events(table.connection, "game", [event.model_dump(mode="json")])
    table.engine.state = updated
