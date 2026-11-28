/** FR-STG-07 / AC-10: pure evaluation of the real generated T25 timeline. */
import type { Clip, SeatIndex, Timeline } from "../shared/types";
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
import { compareClips, validatedTime } from "./validation";

export type {
  ActiveAudio,
  ActiveClip,
  CameraState,
  CharacterState,
  StageState,
} from "./state";
export type { LoadedEnvelopes } from "./envelope";
export { sampleEnvelope, ENVELOPE_SAMPLE_MS } from "./envelope";
export { TimelineEvaluationError } from "./validation";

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
