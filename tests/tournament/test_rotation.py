"""T-14 的轮座映射、同牌公平及 Q-008 数据边界验收。"""

from __future__ import annotations

import itertools
import json
from collections import Counter
from dataclasses import FrozenInstanceError

import pytest
from hypothesis import given
from hypothesis import strategies as st

from pkddz.core import CardId
from pkddz.tournament import (
    Deal,
    Rotation,
    canonical_bytes,
    create_dealset,
    dealset_id,
    rotations,
)

# 使用非名称排序的选手，逐项固定 perm_idx 的含义，不以实现中的排列器做期望。
AGENT_IDS = ("zulu", "alpha", "中间")
EXPECTED_SEAT_MAPS = (
    {"0": "zulu", "1": "alpha", "2": "中间"},
    {"0": "zulu", "1": "中间", "2": "alpha"},
    {"0": "alpha", "1": "zulu", "2": "中间"},
    {"0": "alpha", "1": "中间", "2": "zulu"},
    {"0": "中间", "1": "zulu", "2": "alpha"},
    {"0": "中间", "1": "alpha", "2": "zulu"},
)


@pytest.fixture
def deal() -> Deal:
    return Deal(
        idx=0,
        hands=(
            tuple(map(CardId, range(17))),
            tuple(map(CardId, range(17, 34))),
            tuple(map(CardId, range(34, 51))),
        ),
        bottom=tuple(map(CardId, (51, 52, 53))),
        landlord_seat=0,
    )


@pytest.mark.parametrize("perm_idx,expected", tuple(enumerate(EXPECTED_SEAT_MAPS)))
def test_each_perm_idx_has_exact_seat_to_agent_mapping(deal, perm_idx, expected):
    rotation = rotations(deal, AGENT_IDS)[perm_idx]
    assert rotation.perm_idx == perm_idx
    assert rotation.seat_map == expected
    assert rotation.agents_by_seat == tuple(expected.values())
    assert rotation.deal is deal
    assert json.loads(json.dumps(rotation.seat_map)) == expected


def test_six_unique_complete_permutations_in_fixed_order(deal):
    group = rotations(deal, AGENT_IDS)
    assert isinstance(group, tuple)
    assert len(group) == 6
    assert tuple(item.perm_idx for item in group) == (0, 1, 2, 3, 4, 5)
    assert tuple(item.seat_map for item in group) == EXPECTED_SEAT_MAPS
    assert len({item.agents_by_seat for item in group}) == 6
    assert all(set(item.agents_by_seat) == set(AGENT_IDS) for item in group)


@pytest.mark.parametrize("agent_id", AGENT_IDS)
def test_each_agent_is_landlord_and_each_farmer_twice(deal, agent_id):
    group = rotations(deal, AGENT_IDS)
    occupied = Counter(item.agents_by_seat.index(agent_id) for item in group)
    assert occupied == {0: 2, 1: 2, 2: 2}
    assert (
        sum(item.seat_map[str(item.deal.landlord_seat)] == agent_id for item in group)
        == 2
    )


@pytest.mark.parametrize("perm_idx", range(6))
def test_cards_stay_at_fixed_seats_and_bottom_stays_separate(deal, perm_idx):
    rotation = rotations(deal, AGENT_IDS)[perm_idx]
    unchanged = rotation.deal
    assert unchanged.landlord_seat == 0
    assert unchanged.hands is deal.hands
    assert unchanged.bottom is deal.bottom
    assert unchanged.hands[0] == tuple(range(17))
    assert unchanged.hands[1] == tuple(range(17, 34))
    assert unchanged.hands[2] == tuple(range(34, 51))
    assert unchanged.bottom == (51, 52, 53)
    assert tuple(map(len, unchanged.hands)) == (17, 17, 17)
    cards = (*itertools.chain.from_iterable(unchanged.hands), *unchanged.bottom)
    assert Counter(cards) == Counter(range(54))
    assert set(unchanged.bottom).isdisjoint(
        itertools.chain.from_iterable(unchanged.hands)
    )


def test_each_agent_receives_each_same_hand_twice(deal):
    group = rotations(deal, AGENT_IDS)
    for agent_id in AGENT_IDS:
        _assert_hand_exposure(group, agent_id, deal)


def _assert_hand_exposure(group, agent_id, deal):
    received = Counter(
        item.deal.hands[item.agents_by_seat.index(agent_id)] for item in group
    )
    assert received == Counter(dict.fromkeys(deal.hands, 2))
    landlord_bottoms = [
        item.deal.bottom for item in group if item.seat_map["0"] == agent_id
    ]
    assert landlord_bottoms == [deal.bottom, deal.bottom]


def test_two_existing_deals_produce_twelve_distinct_deal_permutation_pairs():
    ds = create_dealset("T-14", 2)
    groups = tuple(rotations(deal, AGENT_IDS) for deal in ds.deals)
    games = tuple(itertools.chain.from_iterable(groups))
    assert len(games) == 12
    assert Counter(item.deal.idx for item in games) == {0: 6, 1: 6}
    assert len({(item.deal.idx, item.perm_idx) for item in games}) == 12
    assert tuple(item.seat_map for item in groups[0]) == EXPECTED_SEAT_MAPS
    assert tuple(item.seat_map for item in groups[1]) == EXPECTED_SEAT_MAPS
    assert all(item.deal is ds.deals[item.deal.idx] for item in games)
    assert Counter(item.seat_map["0"] for item in games) == dict.fromkeys(AGENT_IDS, 4)


@given(seed=st.text(max_size=40))
def test_repeated_rotations_are_deterministic_and_preserve_dealset_bytes(seed):
    ds = create_dealset(seed, 2)
    before = canonical_bytes(ds)
    original_id = dealset_id(ds)
    agent_ids = list(AGENT_IDS)
    first = rotations(ds.deals[0], agent_ids)
    rotations(ds.deals[1], tuple(reversed(agent_ids)))
    assert rotations(ds.deals[0], agent_ids) == first
    assert agent_ids == list(AGENT_IDS)
    assert canonical_bytes(ds) == before
    assert dealset_id(ds) == original_id


def test_input_agent_order_defines_permutations_without_sorting(deal):
    agent_ids = ("中间", "zulu", "alpha")
    group = rotations(deal, agent_ids)
    assert group[0].agents_by_seat == agent_ids
    assert group[1].agents_by_seat == ("中间", "alpha", "zulu")
    assert group[5].agents_by_seat == ("alpha", "zulu", "中间")


def test_results_snapshot_input_and_return_independent_seat_maps(deal):
    agent_ids = list(AGENT_IDS)
    group = rotations(deal, agent_ids)
    agent_ids.reverse()
    mapping = group[0].seat_map
    mapping["0"] = "changed"
    assert group[0].seat_map == EXPECTED_SEAT_MAPS[0]
    assert group[1].seat_map == EXPECTED_SEAT_MAPS[1]
    assert group[0].agents_by_seat == AGENT_IDS
    with pytest.raises(FrozenInstanceError):
        group[0].perm_idx = 5


@pytest.mark.parametrize("agent_ids", [(), ("a",), ("a", "b"), ("a", "b", "c", "d")])
def test_requires_exactly_three_agents(deal, agent_ids):
    with pytest.raises(ValueError, match="三个"):
        rotations(deal, agent_ids)


@pytest.mark.parametrize("agent_ids", [("a", "a", "b"), ("a", "b", "b"), ("a",) * 3])
def test_requires_distinct_agent_ids(deal, agent_ids):
    with pytest.raises(ValueError, match="不同选手"):
        rotations(deal, agent_ids)


@pytest.mark.parametrize("agent_ids", ["abc", b"abc", ("a", 1, "b"), ("a", None, "b")])
def test_requires_a_list_of_string_ids(deal, agent_ids):
    with pytest.raises(ValueError):
        rotations(deal, agent_ids)


@pytest.mark.parametrize("perm_idx", [-1, 6, 100, True, False, "0", 0.0])
def test_rotation_rejects_invalid_perm_idx(deal, perm_idx):
    with pytest.raises(ValueError, match="perm_idx"):
        Rotation(deal, perm_idx, AGENT_IDS)


def test_agent_ids_are_opaque_without_added_naming_restrictions(deal):
    agent_ids = ("", " agent ", "选手/三")
    assert rotations(deal, agent_ids)[0].seat_map == {
        "0": "",
        "1": " agent ",
        "2": "选手/三",
    }
