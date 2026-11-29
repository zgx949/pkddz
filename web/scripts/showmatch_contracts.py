"""Export the S2 public models and the approved narrow publication profile."""

from typing import get_type_hints

from pydantic import TypeAdapter

from pkddz.server.showmatch_models import (
    ShowmatchCreate,
    ShowmatchLive,
    ShowmatchStatus,
)
from pkddz.show import ShowmatchTimeline, Timeline
from pkddz.show.showmatch_models import PlaySegment


def showmatch_contracts() -> dict[str, object]:
    """Prove the nested timeline binding before exporting any additional roots."""
    if get_type_hints(PlaySegment)["timeline"] is not Timeline:
        raise ValueError("Showmatch play timeline no longer binds the legacy Timeline")
    roots = (ShowmatchTimeline, ShowmatchLive, ShowmatchStatus, ShowmatchCreate)
    return {root.__name__: TypeAdapter(root).json_schema() for root in roots}
