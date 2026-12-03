/** In-flight resources belong to one active clip and one transport generation. */
import type { ActiveAudio, AudioClip, Immutable } from "../../timeline/state";
import { DecodedCache } from "../transport/decoded-cache";
import { localAudioPath } from "../transport/media";
import type { AudioRuntime, SoundHandle } from "../types";

interface Entry {
  readonly abort: AbortController;
  readonly naturalEntry: boolean;
  handle?: SoundHandle;
}

export interface VoicePosition {
  readonly audio: readonly ActiveAudio[];
  readonly elapsedMs: number;
  readonly rate: number;
}

export interface VoiceSettings {
  readonly runtime: AudioRuntime;
  readonly origin: string;
  readonly volume: number;
  readonly position: () => VoicePosition;
  readonly fail: () => void;
}

function voiceKey(audio: ActiveAudio): string {
  const clip = audio.clip;
  return JSON.stringify([
    clip.id, clip.event_seq, clip.start_ms, clip.duration_ms, clip.payload.src,
  ]);
}

/** Sources are generation-local; decoded buffers are bounded and reused by src. */
export class VoiceBank {
  private readonly entries = new Map<string, Entry>();
  private readonly cache: DecodedCache;
  private generation = 0;

  constructor(private readonly settings: VoiceSettings) {
    this.cache = new DecodedCache(settings.runtime);
  }

  prefetch(clips: readonly Immutable<AudioClip>[]): void {
    const generation = this.generation;
    clips.forEach((clip) => {
      const path = localAudioPath(clip.payload.src, this.settings.origin);
      if (!path) return;
      void this.cache.load(path).catch(() => {
        if (generation === this.generation) this.settings.fail();
      });
    });
  }

  sync(audio: readonly ActiveAudio[], previousTimeMs?: number): void {
    const desired = new Set(audio.slice(0, 3).map(voiceKey));
    this.entries.forEach((entry, key) => {
      if (desired.has(key)) return;
      entry.abort.abort(); entry.handle?.stop(); this.entries.delete(key);
    });
    audio.slice(0, 3).forEach((item) => { this.ensure(item, previousTimeMs); });
  }

  clear(cancelPending = true): void {
    ++this.generation;
    this.entries.forEach((entry) => {
      entry.abort.abort(); entry.handle?.stop();
    });
    this.entries.clear();
    if (cancelPending) this.cache.cancelPending();
  }

  private ensure(audio: ActiveAudio, previousTimeMs?: number): void {
    const key = voiceKey(audio);
    if (this.entries.has(key)) return;
    const naturalEntry = previousTimeMs !== undefined
      && previousTimeMs < audio.clip.start_ms && audio.offsetMs <= 100;
    const entry: Entry = { abort: new AbortController(), naturalEntry };
    this.entries.set(key, entry);
    const path = localAudioPath(audio.clip.payload.src, this.settings.origin);
    if (!path) { this.settings.fail(); return; }
    void this.load(key, entry, path);
  }

  private async load(key: string, entry: Entry, path: string): Promise<void> {
    try {
      const data = await this.cache.load(path);
      if (entry.abort.signal.aborted || this.entries.get(key) !== entry) return;
      const position = this.settings.position();
      const audio = position.audio.find((item) => voiceKey(item) === key);
      if (!audio || this.settings.runtime.state !== "running") return;
      // A normal animation-frame crossing must retain the start of short words.
      // Explicit mid-clip unlocks/seeks still preserve their requested offset.
      const elapsed = audio.offsetMs + position.elapsedMs;
      const offset = entry.naturalEntry && elapsed <= 100 ? 0 : elapsed / 1000;
      const clipEnd = audio.clip.duration_ms / 1000;
      const duration = Math.min(clipEnd, data.duration) - offset;
      if (duration <= 0 || !Number.isFinite(duration)) return;
      entry.handle = this.settings.runtime.voice(data, {
        offset, duration, rate: position.rate, volume: this.settings.volume,
      });
    } catch {
      if (!entry.abort.signal.aborted && this.entries.get(key) === entry) {
        this.settings.fail();
      }
    }
  }
}
