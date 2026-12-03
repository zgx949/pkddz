/** Imperative transport observer; never advances or mutates the show timeline. */
import { collectCues } from "./voices/cues";
import { browserAudioAvailable, createBrowserAudio } from "./transport/native";
import { RuntimeCleanup } from "./transport/runtime-cleanup";
import {
  AUDIO_FAILURE, MUTED_AUDIO, audioVolume,
  type AudioFrame, type AudioOptions, type AudioRuntime, type AudioSnapshot,
  type SoundHandle, type StageAudio,
} from "./types";
import { VoiceBank, type VoicePosition } from "./voices/voices";
import { MusicTransport } from "./bgm/transport";
import { musicFrame } from "./bgm/frames";

function validFrame(frame: AudioFrame): boolean {
  return Number.isFinite(frame.rate) && frame.rate >= 0.25 && frame.rate <= 8
    && (!frame.state || Number.isFinite(frame.state.timeMs));
}

function changedTransport(previous: AudioFrame, next: AudioFrame): boolean {
  return previous.identity.gameId !== next.identity.gameId
    || previous.identity.revision !== next.identity.revision
    || previous.seekId !== next.seekId || previous.rate !== next.rate
    || previous.playing !== next.playing
    || (next.state?.timeMs ?? 0) < (previous.state?.timeMs ?? 0);
}

class Controller implements StageAudio {
  readonly music: MusicTransport;
  private snapshot: AudioSnapshot = MUTED_AUDIO;
  private readonly listeners = new Set<() => void>();
  private readonly cues = new Set<SoundHandle>();
  private readonly clock: () => number;
  private readonly available: () => boolean;
  private runtime: AudioRuntime | null = null;
  private readonly cleanup = new RuntimeCleanup(() => this.runtime);
  private voices: VoiceBank | null = null;
  private frame: AudioFrame | null = null;
  private observed = 0;
  private unlocking = false;
  private generation = 0;

  constructor(private readonly options: AudioOptions) {
    this.clock = options.clock ?? (() => performance.now());
    this.music = new MusicTransport(this.clock);
    this.available = options.available ?? browserAudioAvailable;
    if (!this.available()) this.snapshot = { mode: "unavailable", issue: null };
  }

  getSnapshot = (): AudioSnapshot => this.snapshot;

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    const unsubscribe = this.music.subscribe(listener);
    return () => { this.listeners.delete(listener); unsubscribe(); };
  };

  update(frame: AudioFrame): void {
    if (this.snapshot.mode === "disposed") return;
    if (!validFrame(frame)) {
      this.music.detach(); this.clear(); this.fail(); return;
    }
    const previous = this.frame;
    let reset = !previous || changedTransport(previous, frame);
    if (previous && this.drifted(frame)) reset = true;
    if (reset) this.clear();
    this.frame = frame; this.observed = this.clock();
    this.music.update(musicFrame(frame));
    if (this.snapshot.mode !== "enabled") return;
    if (this.runtime?.state !== "running") { this.interrupted(); return; }
    this.voices?.prefetch(frame.prefetch ?? []);
    if (!frame.playing || !frame.state) { this.clear(false); return; }
    const previousTime = !reset && previous?.playing
      ? previous.state?.timeMs : undefined;
    this.voices?.sync(frame.state.audio, previousTime);
    if (previous && !reset) this.playCues(previous, frame);
  }

  async enable(event: Pick<Event, "isTrusted" | "type">): Promise<void> {
    if (!event.isTrusted || event.type !== "click" || this.unlocking) return;
    if (!this.options.audioFactory && !this.browserGesture(event)) return;
    if (this.snapshot.mode === "disposed" || !this.available()) return;
    this.unlocking = true;
    const generation = ++this.generation;
    try {
      const runtime = this.runtime ?? this.open();
      await runtime.resume();
      if (generation !== this.generation || this.runtime !== runtime) return;
      if (runtime.state !== "running") throw new Error("Audio remains suspended");
      this.set({ mode: "enabled", issue: null });
      this.music.attach(runtime.music);
      this.voices?.prefetch(this.frame?.prefetch ?? []);
      if (this.frame?.playing) this.voices?.sync(this.frame.state?.audio ?? []);
    } catch {
      if (generation === this.generation) {
        this.release(); this.set({ mode: "muted", issue: AUDIO_FAILURE });
      }
    } finally {
      if (generation === this.generation) this.unlocking = false;
    }
  }

  mute(): void {
    if (this.snapshot.mode === "disposed") { this.retryCleanup(); return; }
    this.release();
    this.set({ mode: "muted", issue: this.snapshot.issue });
  }

  dispose(): void {
    if (this.snapshot.mode === "disposed") { this.retryCleanup(); return; }
    this.release(); this.frame = null;
    this.music.dispose();
    this.set({ mode: "disposed", issue: this.snapshot.issue });
    this.listeners.clear();
  }

  private open(): AudioRuntime {
    const runtime = (this.options.audioFactory ?? createBrowserAudio)();
    this.runtime = runtime;
    this.voices = new VoiceBank({
      runtime, origin: this.options.origin ?? location.origin,
      volume: audioVolume(this.options.voiceVolume ?? 0.8),
      position: () => this.position(), fail: () => this.fail(),
    });
    return runtime;
  }

  private browserGesture(event: Pick<Event, "isTrusted" | "type">): boolean {
    return typeof Event !== "undefined" && event instanceof Event
      && typeof navigator !== "undefined"
      && navigator.userActivation?.isActive === true;
  }

  private position(): VoicePosition {
    let elapsedMs = 0;
    if (this.frame?.playing) {
      elapsedMs = Math.max(0, this.clock() - this.observed) * this.frame.rate;
    }
    return {
      audio: this.frame?.state?.audio ?? [], elapsedMs, rate: this.frame?.rate ?? 1,
    };
  }

  private drifted(frame: AudioFrame): boolean {
    const before = this.frame?.state?.timeMs;
    const after = frame.state?.timeMs;
    if (before === undefined || after === undefined || before === after) return false;
    const expected = before + this.position().elapsedMs;
    return Math.abs(expected - after) > 120;
  }

  private playCues(previous: AudioFrame, frame: AudioFrame): void {
    try {
      const volume = audioVolume(this.options.effectsVolume ?? 0.5);
      if (!volume) return;
      const cues = collectCues(previous, frame, this.options);
      for (const cue of cues) {
        if (!this.runtime || this.cues.size >= 2) break;
        const handle = this.runtime.cue(cue.name, volume, frame.rate);
        this.cues.add(handle);
        void handle.ended.then(() => { this.cues.delete(handle); });
      }
    } catch { this.fail(); }
  }

  private interrupted(): void {
    this.music.detach();
    this.clear(); this.set({ mode: "muted", issue: AUDIO_FAILURE });
  }

  private clear(cancelPending = true): void {
    this.voices?.clear(cancelPending);
    this.cues.forEach((cue) => { cue.stop(); }); this.cues.clear();
  }

  private release(): void {
    this.music.detach();
    ++this.generation; this.unlocking = false; this.clear(); this.voices = null;
    if (this.runtime) this.cleanup.retain(this.runtime);
    this.runtime = null;
    this.retryCleanup();
  }

  private retryCleanup(): void {
    const generation = this.generation;
    this.cleanup.retry(() => {
      if (generation === this.generation) this.fail();
    });
  }

  private fail(): void {
    if (this.snapshot.mode === "disposed") return;
    this.set({ ...this.snapshot, issue: AUDIO_FAILURE });
  }

  private set(snapshot: AudioSnapshot): void {
    if (snapshot.mode === this.snapshot.mode
      && snapshot.issue === this.snapshot.issue) {
      return;
    }
    this.snapshot = Object.freeze(snapshot);
    this.listeners.forEach((listener) => { listener(); });
  }
}

/** Silent construction. Only enable(realClick) may create/resume its context. */
export function createStageAudio(options: AudioOptions = {}): StageAudio {
  return new Controller(options);
}
