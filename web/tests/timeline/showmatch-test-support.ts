/** Detached S2 samples plus existing real canonical fixtures for display tests. */
import { showmatch_initial, showmatch_locked,
  showmatch_timeline } from "../../src/shared/contract-samples";
import type { ShowmatchTimeline, Timeline } from "../../src/shared/types";
import backend from "./fixtures/backend-samples.json";
export function bidTimeline(): ShowmatchTimeline {
  return structuredClone(showmatch_locked);
}
export function initialTimeline(): ShowmatchTimeline {
  return structuredClone(showmatch_initial);
}
export function fullTimeline(): ShowmatchTimeline {
  const result: ShowmatchTimeline = structuredClone(showmatch_timeline);
  const play = result.segments[1];
  if (play?.kind !== "play") throw new Error("Missing sample play");
  const canonical = structuredClone(backend.base.timeline) as unknown as Timeline;
  canonical.game_id = result.game_id;
  play.timeline = canonical;
  play.duration_ms = canonical.duration_ms;
  result.duration_ms = play.start_ms + play.duration_ms;
  return result;
}
export function actions(timeline = bidTimeline()) {
  const bid = timeline.segments[0];
  if (bid?.kind !== "bid") throw new Error("Missing sample bid");
  return bid.clips.filter((clip) => clip.track === "bid.action");
}
