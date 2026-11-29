/** Presentation transport uses the existing evaluator; it never advances game facts. */
import type { CameraPreset, Timeline } from "../shared/types";
import { evaluate } from "../timeline/evaluate";
import type { StageState } from "../timeline/state";
import { LiveProgress } from "./live-progress";

export interface ArenaPlaybackState {
  timeline: Timeline | null;
  state: StageState | null;
  mode: "live" | "replay";
  playing: boolean;
  rate: number;
  camera: CameraPreset | null;
  time: number;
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
  };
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
  private draw(patch: Partial<ArenaPlaybackState>): void {
    const next = { ...this.snapshot, ...patch };
    if (next.timeline) next.state = evaluate(next.timeline, next.time);
    if (next.mode === "live" && next.state) this.progress.observe(next.state);
    this.updatedAt = this.now();
    this.snapshot = next;
    this.listeners.forEach((listener) => listener());
  }
  accept = (timeline: Timeline | null): void => {
    const current = this.snapshot;
    if (timeline === current.timeline) return;
    if (timeline === null || timeline.game_id !== current.timeline?.game_id) {
      this.progress.reset(timeline);
      this.draw({ timeline, state: null, time: 0, mode: "live", playing: true });
      if (timeline) this.follow();
      return;
    }
    let time = Math.min(current.time, timeline.duration_ms);
    if (current.mode === "live") time = this.progress.position(timeline);
    this.draw({ timeline, time });
  };
  follow = (): void => {
    const timeline = this.snapshot.timeline;
    let time = 0;
    if (timeline) time = this.progress.position(timeline);
    this.draw({ mode: "live", playing: true, time });
  };
  seek = (time: number): void => {
    if (!Number.isFinite(time)) return;
    const duration = this.snapshot.timeline?.duration_ms ?? 0;
    this.progress.dismiss(this.snapshot.timeline);
    this.draw({
      time: Math.min(duration, Math.max(0, time)),
      mode: "replay",
      playing: false,
    });
  };
  toggle = (): void => this.draw({ mode: "replay", playing: !this.snapshot.playing });
  speed = (rate: number): void => {
    if ([0.5, 1, 2, 4].includes(rate)) this.draw({ rate });
  };
  camera = (camera: CameraPreset | null): void => this.draw({ camera });
  tick = (): void => {
    const state = this.snapshot;
    if (!state.timeline || !state.playing) {
      this.updatedAt = this.now();
      return;
    }
    let rate = state.rate;
    if (state.mode === "live") rate = this.progress.speed(state.timeline, rate);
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
