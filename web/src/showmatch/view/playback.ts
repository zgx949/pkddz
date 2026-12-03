/** Global transport; inner playback always keeps its own canonical local time. */
import type { CameraPreset, ShowmatchTimeline } from "../../shared/types";
import { evaluateShowmatch } from "../../timeline/showmatch-evaluate";
import type { ShowmatchState } from "../../timeline/showmatch-state";
import { ShowmatchProgress } from "../session/progress";
export interface ShowmatchPlaybackState {
  timeline: ShowmatchTimeline | null;
  state: ShowmatchState | null;
  mode: "live" | "replay";
  playing: boolean;
  rate: number;
  time: number;
  camera: CameraPreset | null;
  seekCommandId: number;
  presentationRate: number;
}
export class ShowmatchPlayback {
  private snapshot: ShowmatchPlaybackState = { timeline: null, state: null,
    mode: "live", playing: true, rate: 1, time: 0, camera: null,
    seekCommandId: 0, presentationRate: 1 };
  private listeners = new Set<() => void>();
  private progress = new ShowmatchProgress();
  private entered = new Set<string>();
  private updated = 0;
  private ready = true;
  constructor(private now = () => performance.now()) {}
  getSnapshot = () => this.snapshot;
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  };
  private draw(patch: Partial<ShowmatchPlaybackState>, preserveClock = false): void {
    const next = { ...this.snapshot, ...patch };
    next.state = null;
    if (next.timeline) next.state = evaluateShowmatch(next.timeline, next.time);
    if (next.timeline && next.mode === "live")
      this.progress.observe(next.timeline, next.time);
    next.presentationRate = next.rate;
    this.snapshot = next;
    if (!preserveClock) this.updated = this.now();
    this.listeners.forEach((listener) => listener());
  }
  accept(timeline: ShowmatchTimeline | null, fromStart = false): void {
    const current = this.snapshot;
    if (timeline === current.timeline) return;
    if (timeline?.game_id !== current.timeline?.game_id || !timeline) {
      const beginning = fromStart && !!timeline && !this.entered.has(timeline.game_id);
      if (timeline) this.entered.add(timeline.game_id);
      const time = this.progress.reset(timeline, beginning);
      this.draw({ timeline, time, playing: true, mode: "live",
        seekCommandId: current.seekCommandId + 1 });
      return;
    }
    this.draw({ timeline, time: Math.min(current.time, timeline.duration_ms) }, true);
  }
  connected(ready: boolean): void {
    if (ready === this.ready) return;
    this.ready = ready;
    this.updated = this.now();
  }
  seek = (time: number) => {
    if (!Number.isFinite(time)) return;
    const end = this.snapshot.timeline?.duration_ms ?? 0;
    this.draw({ time: Math.max(0, Math.min(time, end)), mode: "replay", playing: false,
      seekCommandId: this.snapshot.seekCommandId + 1 });
  };
  follow = () => {
    const timeline = this.snapshot.timeline;
    let time = this.snapshot.time;
    if (timeline) time = this.progress.position(timeline, time);
    this.draw({ mode: "live", playing: true, time,
      seekCommandId: this.snapshot.seekCommandId + 1 });
  };
  toggle = () => this.draw({ mode: "replay", playing: !this.snapshot.playing });
  speed = (rate: number) => { if ([0.5, 1, 2, 4].includes(rate)) this.draw({ rate }); };
  finishSelection = () => {
    const current = this.snapshot;
    const play = current.timeline?.segments.find((segment) => segment.kind === "play");
    if (!current.playing || play?.kind !== "play" || current.state?.kind !== "play") return;
    const time = current.state.localTimeMs;
    const beat = play.timeline.clips.find((clip) => clip.id.endsWith(":happy-lift")
      && clip.start_ms <= time && time < clip.start_ms + clip.duration_ms);
    if (beat) this.draw({ time: play.start_ms + beat.start_ms + beat.duration_ms });
  };
  camera = (camera: CameraPreset | null) => this.draw({ camera });
  tick = () => {
    const view = this.snapshot;
    if (!view.timeline || !view.playing || (!this.ready && view.mode === "live")) {
      this.updated = this.now(); return;
    }
    let time = Math.min(view.timeline.duration_ms,
      view.time + Math.max(0, this.now() - this.updated) * view.rate);
    if (view.mode === "live")
      time = this.progress.advance(view.timeline, view.time, time);
    let playing: boolean = view.playing;
    if (view.mode === "replay" && time === view.timeline.duration_ms) playing = false;
    if (time !== view.time || playing !== view.playing) this.draw({ time, playing });
    else this.updated = this.now();
  };
}
