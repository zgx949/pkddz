/** Presentation transport uses the existing evaluator; it never advances game facts. */
import type { CameraPreset, Timeline } from "../../shared/types";
import { evaluate } from "../../timeline/evaluate";
import type { StageState } from "../../timeline/state";
import { LiveProgress } from "./live-progress";

export interface ArenaPlaybackState {
  timeline: Timeline | null;
  state: StageState | null;
  mode: "live" | "replay";
  playing: boolean;
  rate: number;
  camera: CameraPreset | null;
  time: number;
  readonly presentationRate: number;
  readonly seekCommandId: number;
}
export class ArenaPlayback {
  private progress = new LiveProgress();
  private snapshot: ArenaPlaybackState = {
    timeline: null,
    state: null,
    mode: "live",
    playing: true,
    rate: 1,
    camera: null,
    time: 0,
    presentationRate: 1,
    seekCommandId: 0,
  };
  private synchronizedAudio = false;
  private enteredGames = new Set<string>();
  private listeners = new Set<() => void>();
  private updatedAt = 0;
  constructor(private now: () => number = () => performance.now()) {}
  getSnapshot = (): ArenaPlaybackState => this.snapshot;
  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };
  private draw(patch: Partial<ArenaPlaybackState>,
    options: { preserveClock?: boolean } = {}): void {
    const next = { ...this.snapshot, ...patch };
    if (next.timeline) next.state = evaluate(next.timeline, next.time);
    if (next.mode === "live" && next.state) this.progress.observe(next.state);
    next.presentationRate = this.effectiveRate(next);
    if (!options.preserveClock) this.updatedAt = this.now();
    this.snapshot = next;
    this.listeners.forEach((listener) => listener());
  }
  accept = (timeline: Timeline | null, options: { fromStart?: boolean } = {}): void => {
    const current = this.snapshot;
    if (timeline === current.timeline) return;
    if (timeline === null || timeline.game_id !== current.timeline?.game_id) {
      const fromStart = options.fromStart === true && timeline !== null
        && !this.enteredGames.has(timeline.game_id);
      if (timeline) this.enteredGames.add(timeline.game_id);
      this.progress.reset(timeline, { fromStart });
      this.draw({ timeline, state: null, time: 0, mode: "live", playing: true });
      if (timeline && !fromStart) this.followPosition();
      return;
    }
    let time = Math.min(current.time, timeline.duration_ms);
    if (current.mode === "live" && !this.synchronizedAudio)
      time = this.progress.position(timeline);
    // A read must not discard the fraction since the last audible frame.
    const fixedRate = this.synchronizedAudio || this.progress.opening(timeline) > 0;
    const preserveClock = fixedRate && current.playing
      && time === current.time && time < (current.timeline?.duration_ms ?? 0)
      && timeline.rev === current.timeline?.rev;
    this.draw({ timeline, time }, { preserveClock });
  };
  follow = (): void => {
    this.progress.clearOpening();
    this.followPosition(this.snapshot.seekCommandId + 1);
  };
  private followPosition(seekCommandId = this.snapshot.seekCommandId): void {
    const timeline = this.snapshot.timeline;
    let time = 0;
    if (timeline) time = this.progress.position(timeline);
    this.draw({ mode: "live", playing: true, time, seekCommandId });
  }
  seek = (time: number): void => {
    if (!Number.isFinite(time)) return;
    this.progress.clearOpening();
    const duration = this.snapshot.timeline?.duration_ms ?? 0;
    this.progress.dismiss(this.snapshot.timeline);
    this.draw({
      time: Math.min(duration, Math.max(0, time)),
      mode: "replay",
      playing: false,
      seekCommandId: this.snapshot.seekCommandId + 1,
    });
  };
  toggle = (): void => {
    this.progress.clearOpening();
    this.draw({ mode: "replay", playing: !this.snapshot.playing });
  };
  speed = (rate: number): void => {
    if ([0.5, 1, 2, 4].includes(rate)) this.draw({ rate });
  };
  /** Hidden opponents reveal only at landing; this skips a silent local beat,
   * preserving mode, pause state and audio ownership (no seek command). */
  finishSelection = (): void => {
    const current = this.snapshot;
    if (!current.playing) return;
    const beat = current.timeline?.clips.find((clip) => clip.id.endsWith(":happy-lift")
      && clip.start_ms <= current.time && current.time < clip.start_ms + clip.duration_ms);
    if (beat) this.draw({ time: beat.start_ms + beat.duration_ms });
  };
  /** Enabled audio uses a fixed presentation clock, including silent gaps. */
  audioSync = (enabled = false): void => {
    if (this.synchronizedAudio === enabled) return;
    this.synchronizedAudio = enabled;
    this.draw({});
  };
  private effectiveRate(state: ArenaPlaybackState): number {
    if (state.mode === "live" && state.timeline && !this.synchronizedAudio
      && this.progress.opening(state.timeline) === 0)
      return this.progress.speed(state.timeline, state.rate);
    return state.rate;
  }
  camera = (camera: CameraPreset | null): void => this.draw({ camera });
  tick = (): void => {
    const state = this.snapshot;
    if (!state.timeline || !state.playing) {
      this.updatedAt = this.now();
      return;
    }
    const rate = state.presentationRate;
    let time = Math.min(
      state.timeline.duration_ms,
      state.time + Math.max(0, this.now() - this.updatedAt) * rate,
    );
    if (state.mode === "live")
      time = this.progress.advance(state.timeline, state.time, time);
    let playing: boolean = state.playing;
    if (state.mode === "replay" && time === state.timeline.duration_ms) playing = false;
    if (time !== state.time || playing !== state.playing) this.draw({ time, playing });
    else this.updatedAt = this.now();
  };
}
