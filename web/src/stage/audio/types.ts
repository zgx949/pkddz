/** Local presentation audio boundary; no wire or scoring types are changed. */
import type { SfxClip } from "../../shared/types";
import type { AudioClip, Immutable, StageState } from "../../timeline/state";
import type { MusicFrame, MusicRuntime } from "./bgm/types";
import type { MusicTransport } from "./bgm/transport";

export type CueName =
  | "deal" | "play" | "pass" | "tick" | "bomb"
  | "rocket" | "plane" | "win" | "lose";

export interface AudioFrame {
  readonly state: StageState | null;
  readonly identity: { readonly gameId: string; readonly revision: number };
  readonly playing: boolean;
  readonly rate: number;
  /** Increment on every explicit seek/replay, including a seek to the same time. */
  readonly seekId: string | number;
  readonly prefetch?: readonly Immutable<AudioClip>[];
  readonly music?: MusicFrame;
}

export interface AudioSnapshot {
  readonly mode: "muted" | "enabled" | "unavailable" | "disposed";
  /** Fixed, redacted notice persists until a successful explicit unlock. */
  readonly issue: string | null;
}

export interface DecodedAudio {
  readonly duration: number;
  readonly buffer?: AudioBuffer;
}

export interface SoundHandle {
  readonly ended: Promise<void>;
  stop(): void;
}

export interface VoiceRequest {
  readonly offset: number;
  readonly duration: number;
  readonly rate: number;
  readonly volume: number;
}

/** Injectable boundary for real WebAudio or deterministic tests. */
export interface AudioRuntime {
  readonly music?: MusicRuntime;
  readonly state: AudioContextState;
  resume(): Promise<void>;
  close(): Promise<void>;
  load(path: string, signal: AbortSignal): Promise<DecodedAudio>;
  voice(data: DecodedAudio, request: VoiceRequest): SoundHandle;
  cue(name: CueName, volume: number, rate: number): SoundHandle;
}

export interface AudioOptions {
  readonly clock?: () => number;
  readonly audioFactory?: () => AudioRuntime;
  readonly available?: () => boolean;
  readonly origin?: string;
  readonly voiceVolume?: number;
  readonly effectsVolume?: number;
  /** Reserved sfx JSON has no source contract; opt in by explicit clip identity. */
  readonly resolveSoundEffect?: (clip: Immutable<SfxClip>) => CueName | null;
}

export interface StageAudio {
  readonly music: MusicTransport;
  getSnapshot(): AudioSnapshot;
  subscribe(listener: () => void): () => void;
  update(frame: AudioFrame): void;
  /** Pass the native event from the accessible button's real click handler. */
  enable(event: Pick<Event, "isTrusted" | "type">): Promise<void>;
  mute(): void;
  dispose(): void;
}

export const MUTED_AUDIO: AudioSnapshot = Object.freeze({
  mode: "muted", issue: null,
});
export const AUDIO_FAILURE = "本地声音暂不可用，可静音后重试。";

/** Nonfinite volume is silent; all public volume options are bounded to 0..1. */
export function audioVolume(value: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.max(0, Math.min(1, value));
}
