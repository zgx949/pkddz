from stats_fixtures import initialize, snapshots

from pkddz.agents.bots import BotClock, BotDriver, Decision, greedy_bot
from pkddz.engine import GameStatus
from pkddz.stats.scoreboard import build_scoreboard
from pkddz.store import list_games, open_database


class Clock:
    """毫秒假时钟；决策推进由真实 BotDriver 执行。"""

    def __init__(self):
        """初始化确定性时钟。"""
        self.value = 0

    def now(self):
        """返回当前比赛时间。"""
        return self.value

    def utc(self):
        """返回注入的固定墙钟。"""
        return "2026-11-28T00:00:00Z"

    def wait(self, milliseconds):
        """只推进逻辑时间，不睡眠。"""
        self.value += milliseconds


def policy(moves):
    return Decision(greedy_bot(moves).text, delay_ms=7)


async def play_game(connection, game):
    clock = Clock()
    driver = BotDriver(connection, game.id, BotClock(clock.now, clock.utc, clock.wait))
    await driver.engine.start()
    driver.suspend()
    clock.wait(1000000)
    driver.resume()
    while driver.engine.state.status == GameStatus.PLAYING:
        await driver.step(policy)
    state = driver.engine.state
    assert state.status == GameStatus.FINISHED
    return state


async def test_real_bot_two_deals_six_rotations_reopen(tmp_path):
    path = tmp_path / "real-bot.sqlite"
    connection = open_database(path)
    initialize(connection)
    states = []
    for game in list_games(connection):
        states.append(await play_game(connection, game))
    board = build_scoreboard(snapshots(connection), "main")
    assert sum(row.total_score for row in board.rows) == 0
    for row in board.rows:
        verify_bot_row(row, states)
    connection.close()
    reopened = open_database(path)
    assert build_scoreboard(snapshots(reopened), "main") == board
    reopened.close()


def verify_bot_row(row, states):
    expected = sum(score_for(row.agent_id, state) for state in states)
    assert row.total_score == expected
    assert row.games == 12
    assert row.completed_deals == 2
    assert row.forfeits == 0
    assert row.decisions > 0
    assert row.average_decision_ms == 7
    assert row.usage.input_tokens is row.usage.cost_usd is None


def score_for(agent, state):
    seat = next(
        int(seat)
        for seat, owner in state.created.payload.seat_map.items()
        if owner == agent
    )
    return state.result.payload.scores[seat]
