/** Deterministic global segment selection; no lifecycle or wall-clock decisions. */
import type { ShowmatchBidActionClip, ShowmatchBidOverlayClip, ShowmatchBidSegment,
  ShowmatchTimeline } from "../shared/types";
import { evaluate, type LoadedEnvelopes } from "./evaluate";
import { immutableCopy } from "./state";
import { physicalPlay, physicalSeats } from "./showmatch-projection";
import type { BidActionState, BidStageState, ShowmatchState } from "./showmatch-state";
import { showmatchTime } from "./showmatch-validation";
function overlayAt(segment: ShowmatchBidSegment, time: number) {
  const overlays = segment.clips.filter((clip): clip is ShowmatchBidOverlayClip =>
    clip.track === "bid.overlay");
  return overlays.find((clip) => clip.start_ms <= time
    && time < clip.start_ms + clip.duration_ms) ?? overlays.at(-1)!;
}
function bidState(timeline: ShowmatchTimeline, segment: ShowmatchBidSegment,
  timeMs: number): BidStageState {
  const overlayClip = overlayAt(segment, timeMs);
  const attempt = overlayClip.payload.deal_attempt;
  const actions: BidActionState[] = segment.clips.filter(
    (clip): clip is ShowmatchBidActionClip => clip.track === "bid.action"
      && clip.start_ms <= timeMs).map((clip) => ({
    clip, attempt: overlayAt(segment, clip.start_ms).payload.deal_attempt,
    key: JSON.stringify([timeline.game_id, "bid", clip.source.seq, clip.id]),
    elapsedMs: timeMs - clip.start_ms,
    progress: Math.min(1, (timeMs - clip.start_ms) / clip.duration_ms),
  })).filter((item) => item.attempt === attempt);
  const recent = new Map<number, BidActionState>();
  actions.forEach((item) => recent.set(item.clip.payload.physical_seat, item));
  let dealProgress = 1;
  const hasAction = segment.clips.some((clip) => clip.track === "bid.action"
    && clip.start_ms === overlayClip.start_ms);
  if (overlayClip.duration_ms === 600 && !hasAction)
    dealProgress = (timeMs - overlayClip.start_ms) / 600;
  return immutableCopy({ kind: "bid", timeMs, localTimeMs: timeMs, timeline,
    seats: physicalSeats(timeline.roster), overlay: overlayClip.payload,
    overlayClip, recent: [...recent.values()], dealProgress,
    actions: actions.filter((item) => item.elapsedMs < item.clip.duration_ms),
  });
}
export function evaluateShowmatch(timeline: ShowmatchTimeline, time: number,
  envelopes: LoadedEnvelopes = {}): ShowmatchState {
  const timeMs = showmatchTime(timeline, time);
  const bid = timeline.segments[0];
  if (bid?.kind !== "bid") throw new RangeError("Missing bid segment");
  const play = timeline.segments[1];
  if (play?.kind !== "play" || timeMs < play.start_ms)
    return bidState(timeline, bid, timeMs);
  const localTimeMs = timeMs - play.start_ms;
  return immutableCopy({ kind: "play", timeMs, localTimeMs, timeline,
    seats: physicalSeats(timeline.roster),
    bid: overlayAt(bid, bid.duration_ms).payload,
    state: physicalPlay(evaluate(play.timeline, localTimeMs, envelopes),
      play.engine_to_physical),
  });
}
