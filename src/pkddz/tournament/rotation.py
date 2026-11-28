"""tournament 层的同牌六次轮座，只映射选手，不重新发牌（FR-TOUR-02）。

perm_idx 按输入选手索引的字典序固定为 012、021、102、120、201、210。
每个元组依次表示座位 0、1、2 的选手索引；选手 ID 不参与排序。
Q-008 的地主位置固定为 0，三手 17 张及独立底牌原样留给引擎。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from pkddz.tournament.dealset import Deal

_SEAT_COUNT = 3
_PERMUTATIONS = (
    (0, 1, 2),
    (0, 2, 1),
    (1, 0, 2),
    (1, 2, 0),
    (2, 0, 1),
    (2, 1, 0),
)


@dataclass(frozen=True)
class Rotation:
    """一副原始牌组及其中一次轮座，不包含运行状态或比赛结果。

    deal 保留原 Deal；perm_idx 为 0–5；agents_by_seat 按座位 0、1、2
    保存三个不同选手的 ID。无效轮座索引或选手列表抛 ValueError。
    """

    deal: Deal
    perm_idx: int
    agents_by_seat: tuple[str, ...]

    def __post_init__(self) -> None:
        """校验轮座索引，并复制选手列表为不可变元组。"""
        if type(self.perm_idx) is not int or not 0 <= self.perm_idx < len(
            _PERMUTATIONS
        ):
            raise ValueError("perm_idx 必须是 0–5 的整数")
        object.__setattr__(
            self, "agents_by_seat", _validate_agents(self.agents_by_seat)
        )

    @property
    def seat_map(self) -> dict[str, str]:
        """返回 05 §2 的字符串座位键映射，每次返回独立字典。"""
        return dict(zip(("0", "1", "2"), self.agents_by_seat, strict=True))


def rotations(deal: Deal, agent_ids: Sequence[str]) -> tuple[Rotation, ...]:
    """为同一副牌生成固定顺序的六次轮座（FR-TOUR-02）。

    Args:
        deal: 已由 T-13 校验的 Q-008 Deal，地主位置为 0。
        agent_ids: 按调用者顺序给出的三个不同选手 ID，不按名称排序。

    Returns:
        perm_idx 依次为 0–5 的六个 Rotation，共享原 Deal；每名选手在每个
        座位恰好两次。不会修改输入、洗牌、合并底牌或运行比赛。

    Raises:
        ValueError: agent_ids 不是三个不同字符串组成的选手列表。
    """
    participants = _validate_agents(agent_ids)
    return tuple(
        _rotation(deal, participants, perm_idx)
        for perm_idx in range(len(_PERMUTATIONS))
    )


def _validate_agents(agent_ids: Sequence[str]) -> tuple[str, ...]:
    if isinstance(agent_ids, str) or len(agent_ids) != _SEAT_COUNT:
        raise ValueError("轮座需要三个不同选手的 ID")
    if any(not isinstance(agent_id, str) for agent_id in agent_ids):
        raise ValueError("选手 ID 必须是字符串")
    if len(set(agent_ids)) != _SEAT_COUNT:
        raise ValueError("轮座需要三个不同选手的 ID")
    return tuple(agent_ids)


def _rotation(deal: Deal, participants: tuple[str, ...], perm_idx: int) -> Rotation:
    agents_by_seat = tuple(participants[index] for index in _PERMUTATIONS[perm_idx])
    # FR-TOUR-02：只轮换选手，共享不可变的同一副牌以保证同牌公平。
    return Rotation(deal, perm_idx, agents_by_seat)
