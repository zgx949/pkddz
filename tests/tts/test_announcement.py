import pytest

from pkddz.tts import TTSError, speech_text


@pytest.mark.parametrize("taunt", [None, "", " \n"])
@pytest.mark.parametrize(
    "kind,text,expected",
    [
        ("pass", "PASS", "要不起"),
        ("single", "D", "大王"),
        ("pair", "33", "对三"),
        ("triple", "TTT", "三个十"),
        ("bomb", "3333", "炸弹！"),
        ("rocket", "XD", "王炸！"),
        ("straight", "34567", "顺子"),
        ("pair_straight", "334455", "连对"),
        ("plane", "333444", "飞机！"),
        ("plane_with_singles", "33344456", "飞机带单"),
        ("plane_with_pairs", "3334445566", "飞机带对"),
        ("triple_with_single", "3334", "三带一"),
        ("triple_with_pair", "33344", "三带二"),
        ("four_with_two_singles", "333345", "四带二"),
        ("four_with_two_pairs", "33334455", "四带两对"),
    ],
)
def test_no_taunt_uses_system_announcement(taunt, kind, text, expected):
    assert speech_text(taunt, kind=kind, text=text) == expected


def test_existing_taunt_is_preserved():
    assert (
        speech_text(" 这对九你接得住？ ", kind="pair", text="99")
        == " 这对九你接得住？ "
    )


@pytest.mark.parametrize("kind,text", [("unknown", "33"), ("pair", ""), ("pair", "?")])
def test_invalid_system_announcement_fails(kind, text):
    with pytest.raises(TTSError):
        speech_text(None, kind=kind, text=text)
