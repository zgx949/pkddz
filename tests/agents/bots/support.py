"""T12真实磁盘建局和逐步不变量；没有替换引擎或规则实现。"""

from dataclasses import asdict
from itertools import chain

from pkddz.agents.bots import BotClock, BotDriver, random_bot
from pkddz.core import RulesConfig
from pkddz.engine import Dealt, GameCreated, GameStatus
from pkddz.store import GameRecord, append_events, create_game, open_database
from pkddz.tournament import create_dealset

DEFAULT_RULES = RulesConfig()


class Clock:
    """完全可注入的逻辑时钟；策略不持有此可信对象。"""

    def __init__(self, value=0):
        """初始化可恢复比赛时间。"""
        self.value = value

    def now(self):
        """返回当前毫秒。"""
        return self.value

    def utc(self):
        """返回确定性UTC。"""
        return "2026-11-28T00:00:00Z"

    def wait(self, milliseconds):
        """推进假时钟，不真实等待。"""
        self.value += milliseconds

    def binding(self):
        """建立可信驱动绑定。"""
        return BotClock(self.now, self.utc, self.wait)


class Choices:
    """无种子 Random 的可恢复有限选择源，位置由动作历史长度决定。"""

    def __init__(self, position=0):
        """从已完成动作数量恢复选择位置。"""
        self.position = position

    def choose(self, size):
        """返回范围内确定性索引。"""
        self.position += 1
        return (self.position * 2654435761) % size

    def policy(self, moves):
        """注入random策略。"""
        return random_bot(moves, self.choose)


def setup_game(connection, deal, *, game_id="game", rules=DEFAULT_RULES):
    record = GameRecord(
        id=game_id,
        track_id="t12",
        deal_id=f"deal-{deal.idx}",
        perm_idx=0,
        seat_map={"0": "random0", "1": "random1", "2": "random2"},
    )
    create_game(connection, record)
    header = dict(game_id=game_id, ts="2026-11-28T00:00:00Z", game_clock_ms=0)
    created = created_event(header, record, rules)
    hands = (tuple(sorted((*deal.hands[0], *deal.bottom))), *deal.hands[1:])
    dealt = Dealt.model_validate(
        {
            **header,
            "seq": 1,
            "type": "Dealt",
            "payload": {
                "hands": hands,
                "bottom": deal.bottom,
                "landlord_seat": 0,
            },
        }
    )
    append_events(
        connection,
        game_id,
        [created.model_dump(mode="json"), dealt.model_dump(mode="json")],
    )


def database(path, *, rules=DEFAULT_RULES):
    connection = open_database(path)
    setup_game(connection, create_dealset("t12-recovery", 1).deals[0], rules=rules)
    return connection


def conservation(state):
    assert state.hands is not None
    cards = (*chain.from_iterable(state.hands), *state.played)
    assert len(cards) == 54
    assert set(cards) == set(range(54))


async def checked_step(driver, policy):
    before = driver.engine.state
    legal = driver.moves()
    response = await driver.step(policy)
    after = driver.engine.state
    assert response.response["ok"]
    action = after.history[-1].payload.move.text
    assert action in {move.text for move in legal}
    if before.last_move is None:
        assert action != "PASS"
    if before.passes == 1 and action == "PASS":
        assert after.last_move is None
        assert after.next_seat == before.last_seat
    conservation(after)
    if any(not hand for hand in after.hands):
        assert after.status == GameStatus.FINISHED
    return after


async def finish(driver, policy):
    steps = 0
    while driver.engine.state.status == GameStatus.PLAYING:
        await checked_step(driver, policy)
        steps += 1
    state = driver.engine.state
    assert state.status == GameStatus.FINISHED
    assert state.result is not None
    assert sum(state.result.payload.scores) == 0
    return steps


async def started(connection, clock):
    driver = BotDriver(connection, "game", clock.binding())
    await driver.engine.start()
    return driver


def created_event(header, record, rules):
    return GameCreated.model_validate(
        {
            **header,
            "seq": 0,
            "type": "GameCreated",
            "payload": {
                "deal_id": record.deal_id,
                "dealset_id": "t12",
                "perm_idx": 0,
                "seat_map": record.seat_map,
                "rules_version": rules.version,
                "rules_config": asdict(rules),
                "prompt_version": "t12",
            },
        }
    )
