"""Performance planning from validated actions, never from guessed card order."""

import re

from pkddz.engine import ActionPlayed, WireMove
from pkddz.tts import SpeechRequest, VoiceProfile

DEFAULT_VOICE_PROFILES = (
    VoiceProfile(
        "multi_female_qiaopinv_v3_uranus_bigtts",
        "zh",
        ("活泼俏皮、带点小得意地念牌",),
        1.08,
        label="俏皮女声 3.0",
    ),
    VoiceProfile(
        "multi_female_tvbnv_v3_uranus_bigtts",
        "zh",
        ("港剧御姐气场、干脆利落地念牌",),
        1.08,
        label="TVB女声 3.0",
    ),
    VoiceProfile(
        "multi_female_sichuandialectfemalevoicedb_3_v3_uranus_bigtts",
        "zh-CN-x-sichuan",
        ("川渝妹子打牌爽朗脆生",),
        1.08,
        label="安逸川妹 3.0",
    ),
)
RANK_NAMES = (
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
CALLOUTS = {
    "single": "{main}",
    "pair": "对{main}",
    "triple": "三个{main}",
    "triple_with_single": "三个{main}带一张",
    "triple_with_pair": "三个{main}带一对",
    "straight": "顺子！",
    "pair_straight": "连对！",
    "plane": "飞机起飞！",
    "plane_with_singles": "飞机带单！",
    "plane_with_pairs": "飞机带对！",
    "four_with_two_singles": "四带二！",
    "four_with_two_pairs": "四带两对！",
    "bomb": "四个{main}，炸弹！",
    "rocket": "王炸！",
}
PASS_WORDS = ("要不起", "过", "不要")
PASS_TAGS = ("sighs", "indifferent", "frustrated")
LONG_STRAIGHT = 7
TWO_CARDS = 2
EMOTIONS = {
    "smug": "sarcastic",
    "shocked": "surprised",
    "happy": "happy",
    "sad": "sad",
    "angry": "angry",
    "thinking": "thoughtful",
}
# The closed official unidirectional 3.0 inline-tag set.
OFFICIAL_TAGS = frozenset(
    (
        "happy",
        "excited",
        "bored",
        "sad",
        "distressed",
        "angry",
        "nervous",
        "fearful",
        "panicked",
        "surprised",
        "disgusted",
        "disappointed",
        "hopeless",
        "desperate",
        "frustrated",
        "worried",
        "embarrassed",
        "guilty",
        "curious",
        "puzzled",
        "thoughtful",
        "confident",
        "serious",
        "commanding",
        "pleading",
        "reassuring",
        "sarcastic",
        "sympathetic",
        "indifferent",
        "very low pitch",
        "low pitch",
        "high pitch",
        "very high pitch",
        "very slow",
        "slow",
        "fast",
        "very fast",
        "very quiet",
        "quiet",
        "loud",
        "very loud",
        "hurried",
        "stammering",
        "whispering",
        "soft",
        "shouting",
        "muttering",
        "weak",
        "tired",
        "in pain",
        "panting",
        "laughing",
        "crying",
        "trembling",
        "laughs",
        "chuckles",
        "giggles",
        "whimpers",
        "cries",
        "sobs",
        "wails",
        "screams",
        "scoffs",
        "inhales",
        "inhales deeply",
        "gasps",
        "exhales",
        "exhales sharply",
        "sighs",
        "pants",
        "wheezing",
        "clears throat",
        "coughs",
        "grunts",
        "groans",
        "sniffs",
        "sneezes",
        "smacks lips",
        "clicks tongue",
        "yawns",
        "laughing hysterically",
        "swallows",
    )
)


def voice_profile(voice_id: str, seat: int) -> VoiceProfile:
    """Known IDs keep dialect when physical seats are remapped to engine seats."""
    for profile in DEFAULT_VOICE_PROFILES:
        if profile.voice_id == voice_id:
            return profile
    if voice_id:
        return VoiceProfile(voice_id, "zh", (), speed=1.08)
    return DEFAULT_VOICE_PROFILES[seat % 3]


def card_callout(move: WireMove, seq: int, seat: int) -> str:
    """Every frozen PatternKind has an explicit spoken representation."""
    if move.kind == "pass":
        return PASS_WORDS[(seq + seat) % len(PASS_WORDS)]
    if move.kind == "straight" and move.length >= LONG_STRAIGHT:
        return "长顺子！"
    return CALLOUTS[move.kind].format(main=RANK_NAMES[move.main_rank])


def clean_taunt(text: str | None) -> str:
    """Strip all bracket expressions, including nested/unmatched brackets."""
    if text is None or text.strip() == "本地策略出牌":
        return ""
    clean = text
    while True:
        updated = re.sub(r"\[[^\[\]]*\]", "", clean)
        if updated == clean:
            break
        clean = updated
    clean = clean.replace("[", "").replace("]", "").strip()
    if clean in {"本地策略出牌", "本地策略", "本地策略不出", "本地策略过牌"}:
        return ""
    return clean


def _remaining(
    event: ActionPlayed, previous: int | None, next_count: int | None
) -> str:
    if event.payload.move.kind == "pass" or previous is None or next_count is None:
        return ""
    if previous > 1 and next_count == 1:
        return "，报单，最后一张！"
    if previous > TWO_CARDS and next_count == TWO_CARDS:
        return "，我只剩两张啦！"
    return ""


def _tags(event: ActionPlayed, alert: str) -> tuple[str, ...]:
    kind = event.payload.move.kind
    if kind == "rocket":
        return ("excited", "laughs")
    tags = (EMOTIONS.get(event.payload.emotion or "", "happy"),)
    if kind == "bomb" or alert:
        return ("excited",)
    if kind == "pass":
        return (PASS_TAGS[(event.seq + int(event.payload.seat)) % 3],)
    if kind in (
        "straight",
        "pair_straight",
        "plane",
        "plane_with_singles",
        "plane_with_pairs",
    ):
        tags = ("confident",)
    return tags


def plan_speech(
    event: ActionPlayed,
    profile: VoiceProfile,
    *,
    prev_hand_count: int | None = None,
    next_hand_count: int | None = None,
) -> SpeechRequest:
    """Always announce cards first; captions never contain acoustic tags."""
    text = card_callout(event.payload.move, event.seq, int(event.payload.seat))
    taunt = clean_taunt(event.payload.taunt)
    if taunt:
        text = text.rstrip("！。，") + "，" + taunt
    alert = _remaining(event, prev_hand_count, next_hand_count)
    text += alert
    tags = _tags(event, alert)
    tagged = "".join(f"[{tag}]" for tag in tags if tag in OFFICIAL_TAGS) + text
    return SpeechRequest(
        text,
        profile.voice_id,
        tagged,
        profile.language_code,
        profile.instructions,
        profile.speed,
        pitch=profile.pitch,
        pronunciation_tone=_pronunciation(text),
    )


def _pronunciation(text: str) -> tuple[str, ...]:
    tones = {"勾": "gou1", "圈": "quan1", "凯": "kai3", "尖": "jian1"}
    return tuple(f"{word}/({tone})" for word, tone in tones.items() if word in text)
