/** Fresh action crossings use game, stream, source sequence, clip and attempt. */
import type { ShowmatchState, BidActionState } from "../../timeline/showmatch-state";
export function bidCues(previous: ShowmatchState | null,
  next: ShowmatchState | null): readonly BidActionState[] {
  if (previous?.kind !== "bid" || next?.kind !== "bid"
    || previous.timeline.game_id !== next.timeline.game_id
    || next.timeMs < previous.timeMs) return [];
  return next.actions.filter((action) => action.clip.start_ms <= next.timeMs
    && (action.clip.start_ms > previous.timeMs
      || (action.clip.start_ms === previous.timeMs
        && !previous.actions.some((item) => item.key === action.key))));
}
