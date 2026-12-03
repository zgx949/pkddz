/** The sole director clock and its outgoing playback/camera commands. */
import type { CameraPreset, Timeline } from "../../shared/types";
import { evaluate } from "../../timeline/evaluate";
import type { DirectorCommand } from "../session/adapter";
import { browserClock, DirectorClock, type ClockSource } from "./clock";
import { freeze, type DirectorSnapshot } from "../editor/model";
import type { StageTimelineSink } from "./stage-sink";

interface PlaybackOptions {
  source?: ClockSource;
  sink?: StageTimelineSink;
  read(): DirectorSnapshot;
  patch(update: Partial<DirectorSnapshot>): void;
  send(command: DirectorCommand): void;
}
export class DirectorPlayback {
  private clock: DirectorClock;
  private frame: number | null = null;
  private lastSent = -Infinity;
  constructor(private readonly options: PlaybackOptions) {
    this.clock = new DirectorClock(options.source ?? browserClock);
  }
  accept(timeline: Timeline): void {
    this.clock.bounds(timeline.duration_ms);
    this.options.sink?.publish(timeline);
    this.options.patch({ timeline: freeze(timeline) });
    this.options.send({
      type: "load",
      game_id: timeline.game_id,
      timeline_rev: timeline.rev,
    });
    this.update();
    this.broadcast(false);
  }
  private update(): void {
    const timeline = this.options.read().timeline;
    if (!timeline) return;
    const time = this.clock.time();
    if (time >= timeline.duration_ms) this.clock.play(false);
    this.options.patch({
      time,
      playing: this.clock.playing,
      rate: this.clock.rate,
      preview: evaluate(timeline, time),
    });
  }
  broadcast = (includeLoad: boolean): void => {
    const state = this.options.read(),
      timeline = state.timeline;
    if (!timeline) return;
    if (includeLoad) {
      this.options.sink?.publish(timeline);
      this.options.send({
        type: "load",
        game_id: timeline.game_id,
        timeline_rev: timeline.rev,
      });
      this.options.send({ type: "camera_override", camera: state.camera });
    }
    this.lastSent = this.clock.source.now();
    this.options.send({
      type: "playhead",
      game_id: timeline.game_id,
      timeline_rev: timeline.rev,
      playing: this.clock.playing,
      t_ms: Math.floor(this.clock.time()),
      rate: this.clock.rate,
      sent_at: Math.max(0, Math.floor(this.clock.source.utc())),
    });
  };
  private stop(): void {
    if (this.frame !== null) this.clock.source.cancel(this.frame);
    this.frame = null;
  }
  private tick = (): void => {
    this.frame = null;
    this.update();
    if (this.clock.source.now() - this.lastSent >= 100 || !this.clock.playing)
      this.broadcast(false);
    if (this.clock.playing) this.frame = this.clock.source.request(this.tick);
  };
  reset(): void {
    this.clock.play(false);
    this.broadcast(false);
    this.clock.seek(0);
    this.stop();
    this.options.sink?.clear?.();
    this.options.send({ type: "camera_override", camera: null });
  }
  dispose(): void {
    this.clock.play(false);
    this.broadcast(false);
    this.stop();
    this.options.sink?.clear?.();
  }
  play = (): void => {
    if (!this.options.read().timeline) return;
    this.clock.play(!this.clock.playing);
    this.update();
    this.broadcast(false);
    this.stop();
    if (this.clock.playing) this.frame = this.clock.source.request(this.tick);
  };
  seek = (time: number): void => {
    this.clock.seek(time);
    this.update();
    this.broadcast(false);
    if (!this.clock.playing) this.stop();
  };
  speed = (rate: number): void => {
    this.clock.speed(rate);
    this.update();
    this.broadcast(false);
  };
  camera = (camera: CameraPreset | null): void => {
    this.options.patch({ camera });
    this.options.send({ type: "camera_override", camera });
  };
  jump = (seq: number): void => {
    const times = this.options
      .read()
      .timeline?.clips.filter((clip) => clip.event_seq >= seq)
      .map((clip) => clip.start_ms);
    if (times?.length) this.seek(Math.min(...times));
  };
}
