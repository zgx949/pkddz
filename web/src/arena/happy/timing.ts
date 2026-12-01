/** Derived presentation copies only: insert silent selection beats, shift each
 * original cue once, and retain original IDs/source sequences for audio ownership. */
import type { Clip, SeatIndex, ShowmatchTimeline, Timeline } from "../../shared/types";
import { sortedRanks } from "../../stage/overlay/card-model";
export const LIFT_MS = 450;
export const LIFT_SUFFIX = ":happy-lift";
type Overlay = Extract<Clip, { track: "overlay" }>;
function moves(timeline: Timeline): Overlay[] {
  const overlays = timeline.clips.filter((clip): clip is Overlay => clip.track === "overlay")
    .sort((a, b) => a.start_ms - b.start_ms || a.event_seq - b.event_seq);
  return overlays.filter((clip, index) => {
    const last = clip.payload.last_move;
    const previous = overlays[index - 1];
    if (!previous || !last || !last.move.text
      || last.move.text === "PASS") return false;
    const key = String(last.seat) as "0" | "1" | "2";
    return sortedRanks(previous.payload.hands[key]) ===
      sortedRanks(clip.payload.hands[key] + last.move.text);
  });
}
export function happyTimeline(source: Timeline | null): Timeline | null {
  if (!source) return null;
  const actions = moves(source);
  const shift = (time: number) => time + LIFT_MS * actions.filter((clip) => clip.start_ms <= time).length;
  const clips: Clip[] = source.clips.map((clip) => {
    const start = shift(clip.start_ms);
    // A held snapshot covers the silent beat. Transient speech is never stretched.
    const end = clip.start_ms + clip.duration_ms;
    const duration = clip.track === "overlay" ? shift(end) - start : clip.duration_ms;
    return { ...clip, start_ms: start, duration_ms: duration };
  });
  actions.forEach((clip, index) => clips.push({ track: "pause", payload: {},
    id: clip.id + LIFT_SUFFIX, event_seq: clip.event_seq,
    start_ms: clip.start_ms + index * LIFT_MS, duration_ms: LIFT_MS }));
  return { ...source, clips: clips as Timeline["clips"],
    duration_ms: source.duration_ms + actions.length * LIFT_MS,
    markers: source.markers.map((marker) => ({ ...marker, t_ms: shift(marker.t_ms) })) };
}
export function happyShowmatch(source: ShowmatchTimeline | null): ShowmatchTimeline | null {
  if (!source) return null;
  const segments = source.segments.map((segment) => {
    if (segment.kind !== "play") return segment;
    const timeline = happyTimeline(segment.timeline)!;
    return { ...segment, timeline, duration_ms: timeline.duration_ms };
  }) as ShowmatchTimeline["segments"];
  const play = segments.find((segment) => segment.kind === "play");
  return { ...source, segments, duration_ms: play?.kind === "play"
    ? play.start_ms + play.duration_ms : source.duration_ms };
}
export function liftAt(timeline: Timeline | null | undefined, time: number) {
  const pause = timeline?.clips.find((clip) => clip.id.endsWith(LIFT_SUFFIX)
    && clip.start_ms <= time && time < clip.start_ms + clip.duration_ms);
  if (!pause) return null;
  const action = timeline?.clips.find((clip): clip is Overlay => clip.track === "overlay"
    && clip.id + LIFT_SUFFIX === pause.id);
  const last = action?.payload.last_move;
  return last && action ? { seat: last.seat as SeatIndex, text: last.move.text,
    at: action.start_ms } : null;
}
/** Sidecar drama keeps its source clock; freeze just before the action in a beat. */
export function sourceTime(timeline: Timeline | null | undefined, time: number): number {
  let removed = 0;
  const pauses = timeline?.clips.filter((clip) => clip.id.endsWith(LIFT_SUFFIX)) ?? [];
  for (const pause of pauses) removed += Math.max(0, Math.min(pause.duration_ms, time - pause.start_ms));
  const selecting = pauses.some((pause) => pause.start_ms <= time && time < pause.start_ms + pause.duration_ms);
  return Math.max(0, time - removed - (selecting ? 0.001 : 0));
}
