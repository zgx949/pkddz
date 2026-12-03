/** Internal presentation values; wire contracts remain in generated shared/types. */
import type {
  AnimName,
  CameraPreset,
  Clip,
  OverlayPayload,
  SeatIndex,
} from "../shared/types";

/** Detached, recursively frozen values returned to director/stage consumers. */
export type Immutable<T> = {
  readonly [Key in keyof T]: Immutable<T[Key]>;
};

export type AnimationClip = Extract<Clip, { track: `anim:${SeatIndex}` }>;
export type AudioClip = Extract<Clip, { track: `audio:${SeatIndex}` }>;

/** An interval currently active under left-closed/right-open matching. */
export interface ActiveClip<Value extends Clip = Clip> {
  readonly clip: Immutable<Value>;
  readonly elapsedMs: number;
  readonly progress: number;
}

/** Ended transient actions return to idle; win/lose retain their completed pose. */
export interface CharacterState {
  readonly seat: SeatIndex;
  readonly anim: AnimName;
  readonly progress: number;
  readonly elapsedMs: number;
  readonly clip: Immutable<AnimationClip> | null;
  readonly active: boolean;
  readonly held: boolean;
  readonly mouthOpen: number;
}

/** Camera commands hold their target; transition time is independent of clip length. */
export interface CameraState {
  readonly preset: CameraPreset;
  readonly previousPreset: CameraPreset;
  readonly transitionProgress: number;
  readonly clip: Immutable<Extract<Clip, { track: "camera" }>> | null;
  readonly elapsedMs: number;
  readonly active: boolean;
}

/** Source offset is timeline elapsed milliseconds, with no implicit playback rate. */
export interface ActiveAudio extends ActiveClip<AudioClip> {
  readonly seat: SeatIndex;
  readonly offsetMs: number;
  readonly mouthOpen: number;
}

/** FR-STG-07: complete state at an explicit timeline time, without player history. */
export interface StageState {
  readonly timeMs: number;
  readonly overlay: Immutable<OverlayPayload>;
  readonly overlayClipId: string;
  readonly characters: readonly [CharacterState, CharacterState, CharacterState];
  readonly camera: CameraState;
  readonly subtitles: readonly ActiveClip<Extract<Clip, { track: "subtitle" }>>[];
  readonly audio: readonly ActiveAudio[];
  readonly effects: readonly ActiveClip<Extract<Clip, { track: "fx" }>>[];
  readonly soundEffects: readonly ActiveClip<Extract<Clip, { track: "sfx" }>>[];
  readonly pauses: readonly ActiveClip<Extract<Clip, { track: "pause" }>>[];
}

/** Clone before freezing so neither an input nor a sibling result is frozen/aliased. */
export function immutableCopy<T>(value: T): T {
  if (Array.isArray(value)) {
    return Object.freeze(value.map(immutableCopy)) as T;
  }
  if (value !== null && typeof value === "object") {
    const entries = Object.entries(value).map(([key, item]) =>
      [key, immutableCopy(item)],
    );
    return Object.freeze(Object.fromEntries(entries)) as T;
  }
  return value;
}

/** Invalid clocks/intervals fail before state is produced. */
export class TimelineEvaluationError extends RangeError {
  constructor(message: string) {
    super(message);
    this.name = "TimelineEvaluationError";
  }
}
