"""Seat identities and understated bots do not affect the rules prompt."""

import pytest

from pkddz.agents import personas
from pkddz.agents.bid_prompts import bid_initial_messages
from pkddz.agents.prompts import load_prompts
from pkddz.core import RulesConfig, classify, parse
from pkddz.engine import bid_observation


@pytest.mark.parametrize("seat", range(3))
def test_fixed_seat_persona_requires_audience_fields(seat):
    profile = personas.PERSONAS[seat]
    prompt = personas.persona_prompt(seat)
    assert profile.name in prompt and profile.voice in prompt
    assert "必须填写taunt、reason、emotion" in prompt
    assert "对手看不到" in prompt and "最多40字" in prompt
    assert "合法动作" in prompt and "换地主不换人设" in prompt


def test_no_persona_keeps_versioned_prompt_exact():
    template = load_prompts()
    assert personas.persona_prompt(None) == ""
    assert template == load_prompts()


def test_bid_opt_in_keeps_frozen_submission_fields():
    observation = bid_observation.BidObservation.model_construct(phase="call")
    old = bid_initial_messages(observation)
    explicit = bid_initial_messages(observation, persona_seat=None)
    assert old == explicit
    content = bid_initial_messages(observation, persona_seat=2)[0]["content"]
    assert "川妹儿" in content and "既有三字段" in content


def test_sparse_bot_reason_never_changes_ordinary_spoken_cards():
    observation = personas.Observation.model_construct(my_hand="3333456")
    ordinary = classify(parse("3"), RulesConfig())
    bomb = classify(parse("3333"), RulesConfig())
    assert personas.bot_drama(ordinary, observation, 0) == {}
    assert personas.bot_drama(bomb, observation, None) == {}
    flavor = personas.bot_drama(bomb, observation, 2)
    assert flavor["reason"] and "taunt" not in flavor
