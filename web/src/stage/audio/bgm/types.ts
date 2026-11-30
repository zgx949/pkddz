/** Local music contracts; independent from voice and game wire formats. */
import type { DecodedAudio, SoundHandle } from "../types";

export type MusicTrack = "lobby" | "game";
export interface MusicFrame {
  readonly track: MusicTrack;
  readonly timeMs: number;
  readonly playing: boolean;
  readonly rate: number;
  readonly gameId: string;
  readonly seekId: string | number;
}
export interface MusicSnapshot {
  readonly enabled: boolean;
  readonly volume: number;
  readonly issue: string | null;
}
export interface MusicRuntime {
  /** Local automation failures; unsubscribing removes this runtime's observer. */
  onFailure?(listener: () => void): () => void;
  load(track: MusicTrack, signal: AbortSignal): Promise<DecodedAudio>;
  loop(data: DecodedAudio, offset: number, rate: number): SoundHandle;
  volume(value: number): void;
}
export interface MusicControl {
  readonly snapshot: MusicSnapshot;
  setEnabled(value: boolean): void;
  setVolume(value: number): void;
}
export const DEFAULT_MUSIC: MusicSnapshot = Object.freeze({
  enabled: true, volume: .12, issue: null,
});
export const MUSIC_FAILURE = "背景音乐暂不可用，人声与对局继续。";
