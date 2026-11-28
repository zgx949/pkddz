/** Temporal checks for generated Timeline values; this is not a wire decoder. */
import type { Clip, OverlayClip, Timeline } from "../shared/types";

/** Invalid clocks/intervals fail before state is produced. */
export class TimelineEvaluationError extends RangeError {
  constructor(message: string) {
    super(message);
    this.name = "TimelineEvaluationError";
  }
}

function timestamp(value: number, label: string): void {
  if (!Number.isSafeInteger(value) || value < 0) {
    throw new TimelineEvaluationError(`${label} must be a nonnegative safe integer`);
  }
}

function finiteData(value: unknown): void {
  if (typeof value === "number" && !Number.isFinite(value)) {
    throw new TimelineEvaluationError("Timeline numbers must be finite");
  }
  if (value !== null && typeof value === "object") {
    Object.values(value).forEach(finiteData);
  }
}

/** Stable order does not depend on source array order or locale. IDs must be unique. */
export function compareClips(left: Clip, right: Clip): number {
  const difference = left.start_ms - right.start_ms || left.event_seq - right.event_seq;
  if (difference !== 0) return difference;
  if (left.id < right.id) return -1;
  if (left.id > right.id) return 1;
  return 0;
}

function validateClip(clip: Clip, duration: number, ids: Set<string>): void {
  timestamp(clip.start_ms, `${clip.id}.start_ms`);
  timestamp(clip.duration_ms, `${clip.id}.duration_ms`);
  timestamp(clip.event_seq, `${clip.id}.event_seq`);
  const end = clip.start_ms + clip.duration_ms;
  if (!Number.isSafeInteger(end) || end > duration) {
    throw new TimelineEvaluationError(`${clip.id} exceeds the timeline`);
  }
  if (ids.has(clip.id)) {
    throw new TimelineEvaluationError(`Duplicate clip ID: ${clip.id}`);
  }
  ids.add(clip.id);
  if (clip.track === "camera") timestamp(clip.payload.transition_ms, "transition_ms");
}

function validateOverlays(overlays: OverlayClip[], duration: number): void {
  if (!overlays.length || (duration === 0 && overlays.length !== 1)) {
    throw new TimelineEvaluationError("Timeline must contain its initial overlay");
  }
  let cursor = 0;
  let previousStart = -1;
  for (const clip of overlays) {
    if (clip.start_ms !== cursor || clip.start_ms <= previousStart) {
      throw new TimelineEvaluationError(
        "Overlay coverage must be continuous and ordered",
      );
    }
    cursor = clip.start_ms + clip.duration_ms;
    previousStart = clip.start_ms;
  }
  if (cursor !== duration) {
    throw new TimelineEvaluationError("Overlay coverage must reach the final endpoint");
  }
}

/** Reject invalid clocks; accept fractional seek times and clamp finite overshoot. */
export function validatedTime(timeline: Timeline, time: number): number {
  if (!Number.isFinite(time)) {
    throw new TimelineEvaluationError("Seek time must be finite");
  }
  timestamp(timeline.duration_ms, "duration_ms");
  finiteData(timeline);
  const ids = new Set<string>();
  timeline.clips.forEach((clip) => validateClip(clip, timeline.duration_ms, ids));
  const overlays = timeline.clips.filter((clip) => clip.track === "overlay");
  validateOverlays(overlays, timeline.duration_ms);
  timeline.markers.forEach((marker) => {
    timestamp(marker.t_ms, "marker.t_ms");
    if (marker.t_ms > timeline.duration_ms) {
      throw new TimelineEvaluationError("Marker exceeds the timeline");
    }
  });
  return Math.max(0, Math.min(time, timeline.duration_ms));
}
