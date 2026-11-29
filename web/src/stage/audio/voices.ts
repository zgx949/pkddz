/** In-flight resources belong to one active clip and one transport generation. */
import type { ActiveAudio } from "../../timeline/state";
import { localAudioPath } from "./media";
import type { AudioRuntime, SoundHandle } from "./types";

interface Entry {
  readonly abort: AbortController;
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

/** No decoded-buffer cache survives a clip, a transport reset, or disposal. */
export class VoiceBank {
  private readonly entries = new Map<string, Entry>();

  constructor(private readonly settings: VoiceSettings) {}

  sync(audio: readonly ActiveAudio[]): void {
    const desired = new Set(audio.slice(0, 3).map(voiceKey));
    this.entries.forEach((entry, key) => {
      if (desired.has(key)) return;
      entry.abort.abort(); entry.handle?.stop(); this.entries.delete(key);
    });
    audio.slice(0, 3).forEach((item) => { this.ensure(item); });
  }

  clear(): void {
    this.entries.forEach((entry) => {
      entry.abort.abort(); entry.handle?.stop();
    });
    this.entries.clear();
  }

  private ensure(audio: ActiveAudio): void {
    const key = voiceKey(audio);
    if (this.entries.has(key)) return;
    const entry: Entry = { abort: new AbortController() };
    this.entries.set(key, entry);
    const path = localAudioPath(audio.clip.payload.src, this.settings.origin);
    if (!path) { this.settings.fail(); return; }
    void this.load(key, entry, path);
  }

  private async load(key: string, entry: Entry, path: string): Promise<void> {
    try {
      const data = await this.settings.runtime.load(path, entry.abort.signal);
      if (entry.abort.signal.aborted || this.entries.get(key) !== entry) return;
      const position = this.settings.position();
      const audio = position.audio.find((item) => voiceKey(item) === key);
      if (!audio || this.settings.runtime.state !== "running") return;
      const offset = (audio.offsetMs + position.elapsedMs) / 1000;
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
