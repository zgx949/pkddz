/** One loop at most; stale loads cannot survive a transport or scene change. */
import { audioVolume, type DecodedAudio, type SoundHandle } from "../types";
import { DEFAULT_MUSIC, MUSIC_FAILURE, type MusicFrame,
  type MusicRuntime, type MusicSnapshot, type MusicTrack } from "./types";

function changed(before: MusicFrame, after: MusicFrame) {
  return before.track !== after.track || before.gameId !== after.gameId
    || before.seekId !== after.seekId || before.rate !== after.rate
    || before.playing !== after.playing || after.timeMs < before.timeMs;
}

export class MusicTransport {
  private snapshot = DEFAULT_MUSIC;
  private listeners = new Set<() => void>();
  private runtime: MusicRuntime | null = null;
  private binding = 0;
  private unsubscribeFailure: (() => void) | null = null;
  private frame: MusicFrame | null = null;
  private observed = 0;
  private generation = 0;
  private handle: SoundHandle | null = null;
  private abort: AbortController | null = null;
  private buffers = new Map<MusicTrack, DecodedAudio>();
  constructor(private now = () => performance.now()) {}
  getSnapshot = (): MusicSnapshot => this.snapshot;
  subscribe = (listener: () => void) => {
    this.listeners.add(listener); return () => { this.listeners.delete(listener); };
  };
  private set(patch: Partial<MusicSnapshot>) {
    const next = { ...this.snapshot, ...patch };
    if (Object.keys(patch).every((key) => next[key as keyof MusicSnapshot]
      === this.snapshot[key as keyof MusicSnapshot])) return;
    this.snapshot = Object.freeze(next);
    this.listeners.forEach((listener) => listener());
  }
  setEnabled = (enabled: boolean) => {
    this.set({ enabled, issue: null });
    this.stop(); this.start();
  };
  setVolume = (volume: number) => {
    this.set({ volume: audioVolume(volume) });
    this.applyVolume();
  };
  private applyVolume() {
    try { this.runtime?.volume(this.snapshot.volume); }
    catch { this.set({ issue: MUSIC_FAILURE }); }
  }
  attach(runtime: MusicRuntime | undefined) {
    this.detach(); this.runtime = runtime ?? null;
    const binding = this.binding;
    this.unsubscribeFailure = runtime?.onFailure?.(() => {
      if (binding !== this.binding || runtime !== this.runtime) return;
      this.stop(); this.set({ issue: MUSIC_FAILURE });
    }) ?? null;
    this.set({ issue: null }); this.applyVolume();
    this.start();
  }
  update(frame: MusicFrame) {
    const previous = this.frame;
    if (!Number.isFinite(frame.timeMs) || !Number.isFinite(frame.rate)
      || frame.rate < .25 || frame.rate > 8) { this.stop(); return; }
    if (previous && (changed(previous, frame) || this.drifted(previous, frame)))
      this.stop();
    this.frame = frame; this.observed = this.now();
    if (!frame.playing) this.stop();
    this.start();
  }
  private drifted(before: MusicFrame, after: MusicFrame) {
    if (!before.playing || before.timeMs === after.timeMs) return false;
    const expected = before.timeMs + Math.max(0, this.now() - this.observed)
      * before.rate;
    return Math.abs(after.timeMs - expected) > 120;
  }
  private start() {
    if (!this.runtime || !this.snapshot.enabled || this.snapshot.issue
      || !this.frame?.playing || this.handle || this.abort) return;
    const frame = this.frame;
    const abort = new AbortController(); this.abort = abort;
    const generation = this.generation;
    void this.load(frame.track, abort.signal).then((data) => {
      if (abort.signal.aborted || generation !== this.generation) return;
      if (!Number.isFinite(data.duration) || data.duration <= 0)
        throw new Error("Music duration unavailable");
      const current = this.frame!;
      const time = current.timeMs + Math.max(0, this.now() - this.observed)
        * current.rate;
      this.handle = this.runtime!.loop(data,
        Math.max(0, time / 1000) % data.duration, current.rate);
    }).catch(() => {
      if (!abort.signal.aborted && generation === this.generation)
        this.set({ issue: MUSIC_FAILURE });
    }).finally(() => { if (this.abort === abort) this.abort = null; });
  }
  private async load(track: MusicTrack, signal: AbortSignal) {
    const cached = this.buffers.get(track);
    if (cached) return cached;
    const data = await this.runtime!.load(track, signal);
    if (!signal.aborted) this.buffers.set(track, data);
    return data;
  }
  private stop() {
    ++this.generation; this.abort?.abort(); this.abort = null;
    const handle = this.handle; this.handle = null;
    try { handle?.stop(); }
    catch { this.set({ issue: MUSIC_FAILURE }); }
  }
  detach() {
    ++this.binding;
    this.unsubscribeFailure?.(); this.unsubscribeFailure = null;
    this.stop(); this.runtime = null; this.buffers.clear();
  }
  dispose() {
    this.detach(); this.frame = null; this.listeners.clear();
  }
}
