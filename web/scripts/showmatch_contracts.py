"""Export the S2 public models and the approved narrow publication profile."""

from typing import get_type_hints

from pydantic import TypeAdapter

from pkddz.server.arena.arena_api import ArenaCreate
from pkddz.server.roles.seat_roles import RoleOptions
from pkddz.server.showmatch.showmatch_models import (
    ShowmatchCreate,
    ShowmatchLive,
    ShowmatchStatus,
)
from pkddz.show import ShowmatchTimeline, Timeline
from pkddz.show.showmatch.showmatch_models import PlaySegment


def showmatch_contracts() -> dict[str, object]:
    """Prove the nested timeline binding before exporting any additional roots."""
    if get_type_hints(PlaySegment)["timeline"] is not Timeline:
        raise ValueError("Showmatch play timeline no longer binds the legacy Timeline")
    roots = (ShowmatchTimeline, ShowmatchLive, ShowmatchStatus, ShowmatchCreate)
    result = {root.__name__: TypeAdapter(root).json_schema() for root in roots}
    result["ArenaCreate"] = TypeAdapter(ArenaCreate).json_schema()
    result["ShowmatchRoleOptions"] = TypeAdapter(RoleOptions).json_schema()
    return result
