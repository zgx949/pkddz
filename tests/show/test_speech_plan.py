import re

import pytest
from tests.show.test_timeline_speech import action
from tests.show.timeline_fixtures import FakeProvider, game, seats

from pkddz.engine import WireMove
from pkddz.show import compile_timeline
from pkddz.show.compile._speech_plan import (
    DEFAULT_VOICE_PROFILES,
    OFFICIAL_TAGS,
    card_callout,
    clean_taunt,
    plan_speech,
)
from pkddz.tts import TTSError

CASES = (
    ("single", "勾"),
    ("pair", "对勾"),
    ("triple", "三个勾"),
    ("triple_with_single", "三个勾带一张"),
    ("triple_with_pair", "三个勾带一对"),
    ("straight", "顺子！"),
    ("pair_straight", "连对！"),
    ("plane", "飞机起飞！"),
    ("plane_with_singles", "飞机带单！"),
    ("plane_with_pairs", "飞机带对！"),
    ("four_with_two_singles", "四带二！"),
    ("four_with_two_pairs", "四带两对！"),
    ("bomb", "四个勾，炸弹！"),
    ("rocket", "王炸！"),
    ("pass", "要不起"),
)


def event_for(kind="pair", *, taunt=None, emotion=None):
    event = action(taunt, kind=kind, text="333JJJ")
    move = event.payload.move.model_copy(update={"main_rank": 8})
    payload = event.payload.model_copy(update={"move": move, "emotion": emotion})
    return event.model_copy(update={"payload": payload})


@pytest.mark.parametrize("kind,expected", CASES)
def test_all_fifteen_patterns_use_validated_main_rank(kind, expected):
    event = event_for(kind)
    assert (
        card_callout(event.payload.move, event.seq, int(event.payload.seat)) == expected
    )


@pytest.mark.parametrize(
    "rank,expected",
    enumerate(
        (
            "三",
            "四",
            "五",
            "六",
            "七",
            "八",
            "九",
            "十",
            "勾",
            "圈",
            "凯",
            "尖",
            "二",
            "小王",
            "大王",
        )
    ),
)
def test_all_spoken_ranks(rank, expected):
    move = WireMove(kind="single", main_rank=rank, length=1, text="ignored")
    assert card_callout(move, 3, 0) == expected


def test_long_straight_and_deterministic_pass_variants():
    move = WireMove(kind="straight", main_rank=8, length=7, text="3456789")
    assert card_callout(move, 3, 0) == "长顺子！"
    passed = event_for("pass").payload.move
    assert {card_callout(passed, seq, 0) for seq in range(12)} == {
        "过",
        "要不起",
        "不要",
    }


@pytest.mark.parametrize("taunt", ["[smug]接得住吗[shocked]", "[[laughs]]接得住吗"])
def test_card_first_taunt_and_injection_stripping(taunt):
    event = event_for(taunt=taunt)
    original = event.model_dump_json()
    request = plan_speech(event, DEFAULT_VOICE_PROFILES[0])
    assert request.text == "对勾，接得住吗"
    assert "[" not in request.text
    assert "smug" not in request.tagged_text
    assert request.pronunciation_tone == ("勾/(gou1)",)
    assert event.model_dump_json() == original


def test_ignore_only_exact_placeholder():
    assert clean_taunt("本地策略出牌") == ""
    assert clean_taunt("本地策略出牌真厉害") == "本地策略出牌真厉害"
    assert clean_taunt("接招[invalid") == "接招invalid"


@pytest.mark.parametrize(
    "taunt,expected",
    [
        ("]接招[", "接招"),
        ("[[laughs]]接招", "接招"),
        ("[bad\ntag]接招", "接招"),
        ("接招[", "接招"),
        ("]接招", "接招"),
        ("[abc[def]ghi]接招", "接招"),
        ("接招\n[bad\ntag]\n啦", "接招\n\n啦"),
    ],
)
def test_malformed_brackets_terminate_and_keep_readable_taunt(taunt, expected):
    assert clean_taunt(taunt) == expected
    request = plan_speech(event_for(taunt=taunt), DEFAULT_VOICE_PROFILES[0])
    assert request.text == "对勾，" + expected
    assert "[" not in request.text and "]" not in request.text


@pytest.mark.parametrize(
    "previous,next_count,tail",
    [
        (3, 2, "我只剩两张啦！"),
        (3, 1, "报单，最后一张！"),
        (2, 1, "报单，最后一张！"),
        (2, 2, ""),
        (1, 1, ""),
        (1, 0, ""),
    ],
)
def test_remaining_alerts_only_on_real_transition(previous, next_count, tail):
    request = plan_speech(
        event_for(),
        DEFAULT_VOICE_PROFILES[0],
        prev_hand_count=previous,
        next_hand_count=next_count,
    )
    assert ("报单" in request.text or "两张" in request.text) == bool(tail)
    assert request.text.endswith(tail)
    passed = plan_speech(
        event_for("pass"),
        DEFAULT_VOICE_PROFILES[0],
        prev_hand_count=previous,
        next_hand_count=next_count,
    )
    assert "报单" not in passed.text and "两张" not in passed.text


@pytest.mark.parametrize(
    "emotion,tag",
    [
        ("smug", "sarcastic"),
        ("shocked", "surprised"),
        ("happy", "happy"),
        ("sad", "sad"),
        ("angry", "angry"),
        ("thinking", "thoughtful"),
    ],
)
def test_emotion_mapping_uses_official_closed_set(emotion, tag):
    assert len(OFFICIAL_TAGS) == 82
    request = plan_speech(event_for(emotion=emotion), DEFAULT_VOICE_PROFILES[0])
    assert request.tagged_text.startswith(f"[{tag}]")
    assert set(re.findall(r"\[([^]]+)\]", request.tagged_text)) <= OFFICIAL_TAGS


@pytest.mark.parametrize(
    "kind,tag",
    [
        ("rocket", "laughs"),
        ("bomb", "excited"),
        ("plane", "confident"),
        ("pass", "sighs"),
    ],
)
def test_pattern_emotions(kind, tag):
    request = plan_speech(event_for(kind), DEFAULT_VOICE_PROFILES[0])
    assert f"[{tag}]" in request.tagged_text


class FailedSpeech(FakeProvider):
    """A recoverable cloud failure never changes validated engine facts."""

    async def synthesize_expressive(self, _request):
        """Return no audio and exercise best-effort presentation."""
        raise TTSError("synthetic timeout")


async def test_live_failure_keeps_clean_subtitles_and_visual_actions():
    provider = FailedSpeech([])
    timeline = await compile_timeline(game(), seats(), provider, best_effort_tts=True)
    assert not any(clip.track.startswith("audio:") for clip in timeline.clips)
    assert any(clip.track == "anim:0" for clip in timeline.clips)
    subtitles = [
        clip.payload["text"] for clip in timeline.clips if clip.track == "subtitle"
    ]
    assert subtitles[0] == "三"
    assert all("[" not in text for text in subtitles)
    with pytest.raises(TTSError):
        await compile_timeline(game(), seats(), provider)
