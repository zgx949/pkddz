"""Shared snapshot projection into providers and legacy presentation compilers."""

from collections.abc import Sequence
from pathlib import Path

from pydantic import JsonValue

from pkddz.agents import personas
from pkddz.engine import GameState
from pkddz.server.seat_roles import RoleSnapshot, role_presentations
from pkddz.server.seat_roles_store import read_snapshot
from pkddz.show import SeatPresentation


def performance(
    snapshot: RoleSnapshot | None, seat: int, *, custom_only: bool = False
) -> personas.RolePerformance | None:
    """Return only this physical seat's resolved style, or the legacy path."""
    if snapshot is None or not snapshot.performance_enabled:
        return None
    if custom_only and not snapshot.customized:
        return None
    return snapshot.roles[seat].performance()


def prompt(
    snapshot: RoleSnapshot | None, seat: int | None, *, bidding: bool = False
) -> str:
    """Server-only styles never enter opponent public observations or taunt memory."""
    if seat is None:
        return ""
    if snapshot is not None and not snapshot.performance_enabled:
        return ""
    names: tuple[str, ...] = ()
    if snapshot is not None:
        names = snapshot.names()
    return personas.persona_prompt(
        seat, bidding=bidding, role=performance(snapshot, seat), names=names
    )


def apply_snapshot(
    database: Path, state: GameState, seats: Sequence[SeatPresentation]
) -> tuple[SeatPresentation, ...]:
    """Resolve a canonical play seat to physical identity using the true seat map."""
    snapshot = read_snapshot(database, state.created.game_id)
    mapping = (0, 1, 2)
    if snapshot is not None and state.created.game_id.startswith("showmatch-"):
        physical_ids = tuple(f"{snapshot.game_id}:p{seat}" for seat in range(3))
        mapping = tuple(
            physical_ids.index(state.created.payload.seat_map[str(seat)])
            for seat in range(3)
        )  # type: ignore[assignment]  # validated triple
    return role_presentations(snapshot, seats, mapping)


def drama_names(snapshot: RoleSnapshot | None) -> tuple[str, ...]:
    """Old archives keep their fixed original spectator performance names."""
    if snapshot is not None:
        return snapshot.names()
    return tuple(profile.name for profile in personas.PERSONAS)


def public_labels(database: Path, game_id: str) -> list[JsonValue] | None:
    """A missing legacy sidecar has no synthetic public role envelope."""
    snapshot = read_snapshot(database, game_id)
    if snapshot is not None:
        return [label.model_dump(mode="json") for label in snapshot.labels()]
    return None


def physical_presentations(
    database: Path, game_id: str, seats: Sequence[SeatPresentation]
) -> tuple[SeatPresentation, ...]:
    """Apply physical-seat labels before the showmatch compiler rotates play seats."""
    return role_presentations(read_snapshot(database, game_id), seats)
