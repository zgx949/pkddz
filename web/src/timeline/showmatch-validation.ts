/** Validate the added dialect and the unmodified canonical timeline first. */
import Ajv2020 from "ajv/dist/2020.js";
import schema from "../shared/contracts.schema.json";
import type { ShowmatchBidOverlay, ShowmatchBidSegment,
  ShowmatchTimeline } from "../shared/types";
import { isFiniteJson } from "../stage/overlay/json-data";
import { isStageTimeline } from "../stage/overlay/contracts";
const ajv = new Ajv2020({ strict: false, strictNumbers: true, ownProperties: true });
ajv.addSchema(schema, "showmatch-timeline");
const shape = ajv.compile<ShowmatchTimeline>({
  $ref: "showmatch-timeline#/$defs/ShowmatchTimeline",
});
const RANKS = /^[3456789TJQKA2XD]*$/;
export function natural(value: number): boolean {
  return Number.isSafeInteger(value) && value >= 0;
}
export function validBidOverlay(value: ShowmatchBidOverlay): boolean {
  const bottom = value.bottom_cards;
  return value.hands.every((hand, index) => RANKS.test(hand)
    && hand.length === value.cards_left[index] && hand.length <= 20)
    && (bottom === null || (bottom.length === 3 && RANKS.test(bottom)))
    && (value.landlord_physical_seat !== null || bottom === null)
    && value.bid_multiplier === 2 ** value.rob_count
    && natural(value.decision_id);
}
function validBid(segment: ShowmatchBidSegment): boolean {
  let cursor = 0;
  let start = -1;
  const ids = new Set<string>();
  const overlays = segment.clips.filter((clip) => clip.track === "bid.overlay");
  for (const clip of overlays) {
    if (clip.start_ms !== cursor || clip.start_ms <= start
      || !validBidOverlay(clip.payload)) return false;
    start = clip.start_ms;
    cursor += clip.duration_ms;
  }
  return overlays.length > 0 && cursor === segment.duration_ms
    && segment.clips.every((clip) => {
      const unique = !ids.has(clip.id);
      ids.add(clip.id);
      return unique && natural(clip.start_ms) && natural(clip.duration_ms)
        && natural(clip.source.seq)
        && natural(clip.start_ms + clip.duration_ms)
        && clip.start_ms + clip.duration_ms <= segment.duration_ms;
    });
}
export function validShowmatch(value: ShowmatchTimeline): boolean {
  if (!natural(value.duration_ms) || !natural(value.rev ?? 1)) return false;
  if (!value.roster.every((seat, index) => seat.physical_seat === index)) return false;
  let cursor = 0;
  return value.segments.every((segment, index) => {
    if ((segment.start_ms ?? 0) !== cursor || !natural(segment.duration_ms))
      return false;
    cursor += segment.duration_ms;
    if (index === 0) return segment.kind === "bid" && validBid(segment);
    return segment.kind === "play"
      && new Set(segment.engine_to_physical).size === 3
      && segment.timeline.game_id === value.game_id
      && segment.duration_ms === segment.timeline.duration_ms
      && isStageTimeline(segment.timeline);
  }) && cursor === value.duration_ms;
}
export function isShowmatchTimeline(value: unknown): value is ShowmatchTimeline {
  try {
    return isFiniteJson(value) && shape(value) && validShowmatch(value);
  } catch { return false; }
}
export function showmatchTime(timeline: ShowmatchTimeline, time: number): number {
  if (!Number.isFinite(time) || Math.abs(time) > Number.MAX_SAFE_INTEGER
    || !isShowmatchTimeline(timeline))
    throw new RangeError("Invalid showmatch timeline");
  return Math.max(0, Math.min(time, timeline.duration_ms));
}
