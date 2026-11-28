from contextlib import closing

import pytest
from support import Choices, Clock, checked_step, database, finish, started

from pkddz.agents.bots import BotDriver, Decision, FaultConfig, faulty_bot, greedy_bot
from pkddz.core import RulesConfig
from pkddz.engine import GameBoundaryError, GameStatus, Seat, build_observation
from pkddz.store import open_database, read_events, read_game


@pytest.mark.parametrize(
    "rules",
    [
        RulesConfig(),
        RulesConfig(allow_four_with_two=False),
        RulesConfig(allow_rocket_as_pair_kicker=True),
    ],
)
async def test_three_seats_rules_and_hidden_information(tmp_path, rules):
    with closing(database(tmp_path / "game.db", rules=rules)) as connection:
        driver = await started(connection, Clock())
        seen = set()
        while driver.engine.state.status == GameStatus.PLAYING:
            state = driver.engine.state
            seen.add(state.next_seat)
            view = build_observation(
                state, state.next_seat, budget=driver.budget.snapshot()
            )
            assert "hands" not in view
            assert "seed" not in view
            assert "events" not in view
            assert "card_ids" not in str(view)
            await checked_step(driver, Choices(len(state.history)).policy)
        assert seen == set(Seat)


async def test_illegal_correction_and_second_failure(tmp_path):
    with closing(database(tmp_path / "game.db")) as connection:
        driver = await started(connection, Clock())
        first = await driver.submit(faulty_bot(FaultConfig()), "bad1")
        assert first.response["reason_code"] == "PARSE_ERROR"
        assert first.response["attempts_left"] == 1
        assert driver.budget.snapshot().submits_left == 1
        second = await driver.submit(faulty_bot(FaultConfig()), "bad2")
        assert second.response["attempts_left"] == 0
        assert driver.engine.state.status == GameStatus.FORFEITED
        assert driver.engine.state.result.payload.cause == "illegal_twice"
        assert sum(driver.engine.state.result.payload.scores) == 0


async def test_first_pass_then_legal_correction(tmp_path):
    with closing(database(tmp_path / "game.db")) as connection:
        driver = await started(connection, Clock())
        result = await driver.submit(Decision("PASS"), "bad-pass")
        assert result.response["reason_code"] == "MUST_PLAY"
        assert (await driver.step(greedy_bot)).response["ok"]
        assert driver.engine.state.turn.payload.turn_id == 2


async def test_fake_clock_timeout_uses_real_budget_and_forfeit(tmp_path):
    with closing(database(tmp_path / "game.db")) as connection:
        driver = await started(connection, Clock())
        legal = greedy_bot(driver.moves())
        result = await driver.submit(
            faulty_bot(FaultConfig(legal.text, 120000)), "late"
        )
        assert result.response["reason_code"] == "BUDGET_EXHAUSTED"
        assert driver.engine.state.result.payload.cause == "timeout"
        assert driver.engine.state.status == GameStatus.FORFEITED


async def test_platform_pause_is_not_player_fault(tmp_path):
    clock = Clock()
    with closing(database(tmp_path / "game.db")) as connection:
        driver = await started(connection, clock)
        original = driver.budget.snapshot()
        driver.suspend()
        driver.suspend()
        clock.wait(999999)
        assert driver.budget.snapshot() == original
        assert driver.engine.state.status == GameStatus.SUSPENDED
        assert read_game(connection, "game").status == "SUSPENDED"
        with pytest.raises(GameBoundaryError):
            await driver.engine.submit(Seat.LANDLORD, 1, "paused", "3")
        with pytest.raises(ValueError, match="暂停"):
            driver.moves()
        assert driver.engine.state.result is None
        driver.resume()
        driver.resume()
        assert read_game(connection, "game").status == "PLAYING"
        assert driver.budget.snapshot() == original
        await finish(driver, Choices().policy)
        assert not any(
            e["type"] == "GameForfeited" for e in read_events(connection, "game")
        )


async def test_reopen_restores_invalid_submission_budget(tmp_path):
    path = tmp_path / "game.db"
    clock = Clock()
    with closing(database(path)) as connection:
        driver = await started(connection, clock)
        await driver.submit(Decision("INVALID", 7), "bad")
        remaining = driver.budget.snapshot()
        del driver
    with closing(open_database(path)) as connection:
        driver = BotDriver(connection, "game", clock.binding())
        assert driver.budget.snapshot() == remaining
        await driver.step(greedy_bot)
