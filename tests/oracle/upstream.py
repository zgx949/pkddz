"""在隔离子进程调用官方规则代码，不导入 pkddz 或修改官方算法。"""

import json
import sys
from collections import Counter

from douzero.env import move_detector, move_selector
from douzero.env.game import GameEnv
from douzero.env.move_generator import MovesGener

FAMILIES = (
    "single",
    "pair",
    "triple",
    "bomb",
    "king_bomb",
    "3_1",
    "3_2",
    "serial_single",
    "serial_pair",
    "serial_triple",
    "serial_3_1",
    "serial_3_2",
    "4_2",
    "4_22",
)


def _official_actions(hand, previous):
    game = GameEnv({})
    game.acting_player_position = "landlord"
    game.info_sets["landlord"].player_hand_cards = hand
    game.card_play_action_seq = []
    if previous:
        game.card_play_action_seq = [previous]
    return game.get_legal_card_play_actions()


def _variant(action, family, previous):
    counts = Counter(action)
    length = 1
    body = action
    wings = []
    if family in (6, 7):
        body = [rank for rank, count in counts.items() if count == 3]
    elif family in (13, 14):
        body = [rank for rank, count in counts.items() if count == 4]
    elif family in (8, 9, 10):
        length = len(counts)
    elif family == 11:
        length = len(action) // 4
        body = action[: length * 3]
        wings = action[length * 3 :]
    elif family == 12:
        length = len(action) // 5
        body = [rank for rank, count in counts.items() if count == 3]
    variant = [family, max(body), length, 4 in Counter(wings).values()]
    if family in (10, 11, 12):
        variant.append(_plane_proof(action, family, previous, length))
    return variant


def _plane_proof(action, family, previous, length):
    body, wings = _plane_parts(action, family, length)
    return {
        "cards": action,
        "body": body,
        "wings": wings,
        "accepted": _accepted_plane(action, family, previous, length),
    }


def _plane_parts(action, family, length):
    if family == 11:
        return action[: length * 3], action[length * 3 :]
    if family == 12:
        counts = Counter(action)
        return (
            [rank for rank in action if counts[rank] == 3],
            [rank for rank in action if counts[rank] != 3],
        )
    return action, []


def _accepted_plane(action, family, previous, length):
    if not previous:
        return True
    rival = move_detector.get_move_type(list(previous))
    if rival["type"] != family or rival.get("len", 1) != length:
        return False
    selector = getattr(move_selector, f"filter_type_{family}_{FAMILIES[family - 1]}")
    return bool(selector([list(action)], list(previous)))


def _generated(hand, previous=()):
    generator = MovesGener(hand)
    actions = {}
    for family, name in enumerate(FAMILIES, start=1):
        _add_family(actions, generator, family, name, previous)
    return [[list(action), variants] for action, variants in sorted(actions.items())]


def _add_family(actions, generator, family, name, previous):
    for action in getattr(generator, f"gen_type_{family}_{name}")():
        key = tuple(sorted(action))
        actions.setdefault(key, []).append(_variant(action, family, previous))


def _evaluate(case):
    hand, previous = case
    # 原始 GameEnv 输出完整返回；额外 provenance 只用于审计配置/裁决差异。
    raw = sorted(
        {tuple(sorted(action)) for action in _official_actions(hand, previous)}
    )
    return {
        "raw": raw,
        "generated": _generated(hand, previous),
        "previous": _generated(previous),
    }


def _recheck(case):
    hand, previous = case["hand"], case["previous"]
    # P2-2：再取官方原始集合；不从被审计的 raw 或 accepted 布尔推导结论。
    rival = move_detector.get_move_type(list(previous))
    generated = _generated(hand, previous)
    candidates = {tuple(action) for action in case["candidates"]}
    selected = [item for item in generated if tuple(item[0]) in candidates]
    for _, variants in selected:
        _recheck_selectors(variants, previous, rival)
    result = {
        "raw": sorted(
            {tuple(sorted(action)) for action in _official_actions(hand, previous)}
        ),
        "generated": selected,
        "previous": _generated(previous),
        "detector": rival,
    }
    if case.get("defect_probe", False):
        result["ud001"] = _ud001_probes(selected, previous)
    return result


def _ud001_probes(selected, previous):
    probes = []
    for action, variants in selected:
        probes.extend(_probe_variants(action, variants, previous))
    return probes


def _probe_variants(action, variants, previous):
    probes = [
        _wing_probe(action, variant, previous)
        for variant in variants
        if variant[0] == 11 and variant[4]["accepted"] is True
    ]
    return [probe for probe in probes if probe is not None]


def _wing_probe(action, variant, previous):
    proof = variant[4]
    wrong_rank = _count_three_max(action)
    if not previous or wrong_rank in proof["body"]:
        return None
    stripped = [rank for rank in action if rank != wrong_rank]
    selector = move_selector.filter_type_11_serial_3_1
    return {
        "cards": action,
        "body": proof["body"],
        "wings": proof["wings"],
        "wrong_rank": wrong_rank,
        "previous_rank": _count_three_max(previous),
        "with_wing": bool(selector([list(action)], list(previous))),
        "without_wing": bool(selector([stripped], list(previous))),
    }


def _count_three_max(action):
    return max(rank for rank, count in Counter(action).items() if count == 3)


def _recheck_selectors(variants, previous, rival):
    for variant in variants:
        if variant[0] in (10, 11, 12):
            variant[4]["accepted"] = _direct_selector(variant, previous, rival)


def _direct_selector(variant, previous, rival):
    family, _, length, _, proof = variant
    if not previous:
        return True
    if family != rival["type"] or length != rival.get("len", 1):
        return False
    selector = getattr(move_selector, f"filter_type_{family}_{FAMILIES[family - 1]}")
    return bool(selector([list(proof["cards"])], list(previous)))


def _dispatch(case):
    if isinstance(case, dict):
        return _recheck(case)
    return _evaluate(case)


def main():
    """逐行返回原始官方结果；异常令子进程失败并保留 stderr。"""
    for line in sys.stdin:
        sys.stdout.write(json.dumps(_dispatch(json.loads(line))) + "\n")


if __name__ == "__main__":
    main()
