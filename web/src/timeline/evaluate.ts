/** FR-STG-07 / AC-10: pure evaluation of the real generated T25 timeline. */
import type { Clip, OverlayClip, SeatIndex, Timeline } from "../shared/types";
import { sampleEnvelope, type LoadedEnvelopes } from "./envelope";
import {
  immutableCopy,
  type ActiveAudio,
  type ActiveClip,
  type AnimationClip,
  type AudioClip,
  type CameraState,
  type CharacterState,
  type StageState,
} from "./state";
import { TimelineEvaluationError } from "./state";

export type {
  ActiveAudio,
  ActiveClip,
  CameraState,
  CharacterState,
  StageState,
} from "./state";
export type { LoadedEnvelopes } from "./envelope";
export { sampleEnvelope, ENVELOPE_SAMPLE_MS } from "./envelope";
export { TimelineEvaluationError } from "./state";

function isActive(clip: Clip, time: number): boolean {
  return clip.start_ms <= time && time < clip.start_ms + clip.duration_ms;
}

function activeValue<Value extends Clip>(clip: Value, time: number): ActiveClip<Value> {
  const elapsedMs = time - clip.start_ms;
  return {
    clip: immutableCopy(clip), elapsedMs, progress: elapsedMs / clip.duration_ms,
  };
}

function activeTrack<Track extends Clip["track"]>(
  clips: Clip[], time: number, track: Track,
): ActiveClip<Extract<Clip, { track: Track }>>[] {
  const matches = clips.filter((clip): clip is Extract<Clip, { track: Track }> =>
    clip.track === track && isActive(clip, time),
  );
  return matches.map((clip) => activeValue(clip, time));
}

function cameraState(clips: Clip[], time: number): CameraState {
  const commands = clips.filter((clip): clip is Extract<Clip, { track: "camera" }> =>
    clip.track === "camera" && clip.start_ms <= time,
  );
  const current = commands.at(-1);
  const previous = commands.at(-2);
  let previousPreset: CameraState["preset"] = "wide";
  if (previous !== undefined) previousPreset = previous.payload.preset;
  if (current === undefined) {
    return {
      preset: "wide", previousPreset: "wide", transitionProgress: 1,
      clip: null, elapsedMs: 0, active: false,
    };
  }
  const elapsedMs = time - current.start_ms;
  let transitionProgress = 1;
  if (current.payload.transition_ms > 0) {
    transitionProgress = Math.min(1, elapsedMs / current.payload.transition_ms);
  }
  return {
    preset: current.payload.preset, previousPreset, transitionProgress,
    clip: immutableCopy(current), elapsedMs, active: isActive(current, time),
  };
}

function audioState(
  clips: Clip[], time: number, envelopes: LoadedEnvelopes,
): ActiveAudio[] {
  const matches = clips.filter((clip): clip is AudioClip =>
    (clip.track === "audio:0" || clip.track === "audio:1" || clip.track === "audio:2")
    && isActive(clip, time),
  );
  return matches.map((clip) => ({
    ...activeValue(clip, time),
    seat: Number(clip.track.slice(-1)) as SeatIndex,
    offsetMs: time - clip.start_ms,
    mouthOpen: audioEnvelope(clip, time, envelopes),
  }));
}

function audioEnvelope(
  clip: AudioClip, time: number, envelopes: LoadedEnvelopes,
): number {
  let samples: readonly number[] | undefined;
  if (Object.hasOwn(envelopes, clip.payload.envelope)) {
    samples = envelopes[clip.payload.envelope];
  }
  return sampleEnvelope(samples, time - clip.start_ms);
}

function characterState(
  clips: Clip[], time: number, seat: SeatIndex, audio: ActiveAudio[],
): CharacterState {
  const commands = clips.filter((clip): clip is AnimationClip =>
    clip.track === `anim:${seat}` && clip.start_ms <= time,
  );
  const current = commands.at(-1);
  const mouthOpen = Math.max(0, ...audio.filter((item) => item.seat === seat)
    .map((item) => item.mouthOpen));
  const idle: CharacterState = {
    seat, anim: "idle", progress: 0, elapsedMs: 0,
    clip: null, active: false, held: false, mouthOpen,
  };
  if (current === undefined) return idle;
  const active = isActive(current, time);
  const terminal = current.payload.anim === "win" || current.payload.anim === "lose";
  const held = !active && terminal;
  if (!active && !held) return idle;
  let progress = 1;
  if (active) progress = (time - current.start_ms) / current.duration_ms;
  return {
    seat, anim: current.payload.anim, progress,
    elapsedMs: Math.min(time - current.start_ms, current.duration_ms),
    clip: immutableCopy(current), active, held, mouthOpen,
  };
}

/**
 * Evaluate at explicit milliseconds. Finite overshoot clamps to [0,duration_ms];
 * nonfinite time, unsafe/invalid timestamps and broken coverage throw RangeError.
 * Generated payloads are trusted as decoded wire values; no resource is loaded.
 * Camera/animation commands supersede earlier commands in (start,event_seq,id)
 * order. Camera holds; terminal poses hold; other ended animations become idle.
 * Other tracks expose every active interval, including overlapping audio.
 * Only overlay matches the final endpoint; zero-length transient clips are empty.
 * Playback pause/rate belongs to the caller's explicit time advancement.
 */
export function evaluate(
  timeline: Timeline, time: number, envelopes: LoadedEnvelopes = {},
): StageState {
  const timeMs = validatedTime(timeline, time);
  const clips = [...timeline.clips].sort(compareClips);
  const overlays = clips.filter((clip) => clip.track === "overlay");
  const overlay = overlays.find((clip) => isActive(clip, timeMs)) ?? overlays.at(-1)!;
  const audio = audioState(clips, timeMs, envelopes);
  return immutableCopy({
    timeMs, overlay: overlay.payload, overlayClipId: overlay.id,
    characters: [
      characterState(clips, timeMs, 0, audio),
      characterState(clips, timeMs, 1, audio),
      characterState(clips, timeMs, 2, audio),
    ],
    camera: cameraState(clips, timeMs), audio,
    subtitles: activeTrack(clips, timeMs, "subtitle"),
    effects: activeTrack(clips, timeMs, "fx"),
    soundEffects: activeTrack(clips, timeMs, "sfx"),
    pauses: activeTrack(clips, timeMs, "pause"),
  });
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
