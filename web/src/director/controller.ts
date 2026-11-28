/** Director state machine: selection generations fence all asynchronous IO. */
import type {
  CameraPreset,
  Event,
  OverrideEdit,
  Timeline,
} from "../shared/types";
import { evaluate } from "../timeline/evaluate";
import type { DirectorAdapter, SyncConnection } from "./adapter";
import { browserClock, DirectorClock, type ClockSource } from "./clock";
import {
  decodeEvents,
  decodeOverrides,
  decodeTimeline,
  DirectorError,
  errorSummary,
} from "./contracts";
import type { StageTimelineSink } from "./stage-sink";

export type { DirectorSnapshot } from "./model";
import { initial, freeze, type DirectorSnapshot } from "./model";
import { appendEdit, importOverride, removeEdit } from "./draft";
import { draftAfterReload } from "./draft";

export class DirectorController {
  private state = initial();
  private listeners = new Set<() => void>();
  private clock: DirectorClock;
  private adapter: DirectorAdapter | null = null;
  private sync: SyncConnection | null = null;
  private session = 0;
  private selection = 0;
  private refresh = 0;
  private abort = new AbortController();
  private selectionAbort = new AbortController();
  private frame: number | null = null;
  private lastSent = -Infinity;
  private revisions = new Map<string, number>();
  constructor(
    source: ClockSource = browserClock,
    private readonly sink?: StageTimelineSink,
  ) {
    this.clock = new DirectorClock(source);
  }
  snapshot = (): DirectorSnapshot => this.state;
  subscribe = (callback: () => void): (() => void) => {
    this.listeners.add(callback);
    return () => this.listeners.delete(callback);
  };
  synchronize = (): void => {
    this.broadcast(true);
  };
  private patch(update: Partial<DirectorSnapshot>): void {
    this.state = { ...this.state, ...update };
    this.listeners.forEach((listener) => listener());
  }
  private fail(error: unknown): void {
    this.patch({ error: errorSummary(error), notice: "" });
  }

  async connect(adapter: DirectorAdapter): Promise<void> {
    this.disconnect();
    const session = this.session;
    this.adapter = adapter;
    this.patch({ connection: "connecting", busy: true, error: "", notice: "" });
    try {
      this.sync = adapter.connect({
        status: (connection) => {
          if (session !== this.session) return;
          this.patch({ connection });
          if (connection === "connected") this.broadcast(true);
        },
        event: (event) => {
          if (session === this.session) void this.receive(event);
        },
      });
      const tracks = await adapter.tracks(this.abort.signal);
      if (session !== this.session) return;
      this.patch({ tracks, busy: false });
      if (tracks[0]) await this.selectTrack(tracks[0].id);
    } catch (error) {
      if (session === this.session) {
        this.sync?.close();
        this.sync = null;
        this.patch({ busy: false, connection: "failed" });
        this.fail(error);
      }
    }
  }

  disconnect = (): void => {
    this.clock.play(false);
    this.broadcast(false);
    this.session++;
    this.selection++;
    this.refresh++;
    this.abort.abort();
    this.selectionAbort.abort();
    this.abort = new AbortController();
    this.selectionAbort = new AbortController();
    this.sync?.close();
    this.sync = null;
    this.adapter = null;
    this.revisions.clear();
    this.sink?.clear?.();
    this.stopFrame();
    this.clock.play(false);
    this.patch({ ...initial(), rate: this.clock.rate });
  };
  dispose = (): void => {
    this.disconnect();
    this.listeners.clear();
    this.sink?.dispose?.();
  };

  async selectTrack(track: string): Promise<void> {
    if (!this.adapter) return;
    const generation = this.resetSelection();
    this.patch({ track, games: [], busy: true });
    try {
      const games = await this.adapter.games(track, this.selectionAbort.signal);
      if (generation !== this.selection) return;
      this.patch({ games, busy: false });
    } catch (error) {
      if (generation === this.selection) {
        this.patch({ busy: false });
        this.fail(error);
      }
    }
  }
  private resetSelection(): number {
    this.selection++;
    this.refresh++;
    this.selectionAbort.abort();
    this.selectionAbort = new AbortController();
    this.clock.play(false);
    this.broadcast(false);
    this.clock.seek(0);
    this.stopFrame();
    this.sink?.clear?.();
    this.sync?.send({ type: "camera_override", camera: null });
    this.patch({
      game: "",
      timeline: null,
      events: [],
      preview: null,
      time: 0,
      playing: false,
      camera: null,
      draft: null,
      savedFile: null,
      dirty: false,
      editable: false,
      saving: false,
      error: "",
      notice: "",
    });
    return this.selection;
  }
  async load(game: string): Promise<void> {
    if (!this.adapter || !game) return;
    const generation = this.resetSelection();
    this.patch({ game, busy: true });
    try {
      const [events, timeline] = await Promise.all([
        this.adapter.events(game, this.selectionAbort.signal),
        this.adapter.timeline(game, this.selectionAbort.signal),
      ]);
      if (generation !== this.selection) return;
      const decoded = decodeEvents(events, game);
      this.patch({ events: freeze(decoded) });
      this.acceptTimeline(timeline);
      this.patch({
        busy: false,
        editable: timeline.rev === 1,
        draft: { base_rev: timeline.rev, edits: [] },
      });
    } catch (error) {
      if (generation === this.selection) {
        this.patch({ busy: false });
        this.fail(error);
      }
    }
  }
  private acceptTimeline(value: Timeline): void {
    const timeline = decodeTimeline(value);
    if (timeline.game_id !== this.state.game)
      throw new DirectorError("时间轴局号不匹配");
    if (timeline.rev < (this.revisions.get(timeline.game_id) ?? 1))
      throw new DirectorError("收到旧版本时间轴，已拒绝");
    this.revisions.set(timeline.game_id, timeline.rev);
    this.clock.bounds(timeline.duration_ms);
    this.sink?.publish(timeline);
    this.patch({ timeline: freeze(timeline), error: "" });
    this.sync?.send({
      type: "load",
      game_id: timeline.game_id,
      timeline_rev: timeline.rev,
    });
    this.updateTime();
    this.broadcast(false);
  }
  async reload(): Promise<void> {
    if (!this.adapter || !this.state.game || this.state.saving) return;
    const generation = this.selection;
    const request = ++this.refresh;
    const game = this.state.game;
    this.patch({ busy: true, error: "", notice: "" });
    try {
      const timeline = await this.adapter.timeline(
        game,
        this.selectionAbort.signal,
      );
      if (generation !== this.selection || request !== this.refresh) return;
      const previous = this.state.timeline?.rev;
      this.acceptTimeline(timeline);
      if (previous !== timeline.rev)
        this.patch(draftAfterReload(this.state, timeline));
      this.patch({ busy: false });
    } catch (error) {
      if (generation === this.selection && request === this.refresh) {
        this.patch({ busy: false });
        this.fail(error);
      }
    }
  }
  private async receive(event: Event): Promise<void> {
    if (event.game_id !== this.state.game) return;
    try {
      decodeEvents([event], this.state.game, event.seq);
      const last = this.state.events.at(-1)?.seq ?? -1;
      if (event.seq <= last) return;
      if (event.seq !== last + 1)
        throw new DirectorError("事件流不连续，请重新载入对局");
      this.patch({
        events: freeze([...this.state.events, structuredClone(event)]),
      });
      if (!this.state.saving) await this.reload();
    } catch (error) {
      this.fail(error);
    }
  }

  private updateTime(): void {
    const timeline = this.state.timeline;
    if (!timeline) return;
    const time = this.clock.time();
    if (time >= timeline.duration_ms) this.clock.play(false);
    this.patch({
      time,
      playing: this.clock.playing,
      rate: this.clock.rate,
      preview: evaluate(timeline, time),
    });
  }
  private broadcast(includeLoad: boolean): void {
    const timeline = this.state.timeline;
    if (!timeline || !this.sync) return;
    if (includeLoad) {
      this.sink?.publish(timeline);
      this.sync.send({
        type: "load",
        game_id: timeline.game_id,
        timeline_rev: timeline.rev,
      });
      this.sync.send({ type: "camera_override", camera: this.state.camera });
    }
    this.lastSent = this.clock.source.now();
    this.sync.send({
      type: "playhead",
      game_id: timeline.game_id,
      timeline_rev: timeline.rev,
      playing: this.clock.playing,
      t_ms: Math.floor(this.clock.time()),
      rate: this.clock.rate,
      sent_at: Math.max(0, Math.floor(this.clock.source.utc())),
    });
  }
  private stopFrame(): void {
    if (this.frame !== null) this.clock.source.cancel(this.frame);
    this.frame = null;
  }
  private tick = (): void => {
    this.frame = null;
    this.updateTime();
    if (this.clock.source.now() - this.lastSent >= 100 || !this.clock.playing)
      this.broadcast(false);
    if (this.clock.playing) this.frame = this.clock.source.request(this.tick);
  };
  play = (): void => {
    if (!this.state.timeline) return;
    this.clock.play(!this.clock.playing);
    this.updateTime();
    this.broadcast(false);
    this.stopFrame();
    if (this.clock.playing) this.frame = this.clock.source.request(this.tick);
  };
  seek = (time: number): void => {
    this.clock.seek(time);
    this.updateTime();
    this.broadcast(false);
    if (!this.clock.playing) this.stopFrame();
  };
  speed = (rate: number): void => {
    this.clock.speed(rate);
    this.updateTime();
    this.broadcast(false);
  };
  camera = (camera: CameraPreset | null): void => {
    this.patch({ camera });
    this.sync?.send({ type: "camera_override", camera });
  };
  jump = (seq: number): void => {
    const times = this.state.timeline?.clips
      .filter((clip) => clip.event_seq >= seq)
      .map((clip) => clip.start_ms);
    if (times?.length) this.seek(Math.min(...times));
  };
  add(edit: OverrideEdit): void {
    try {
      this.patch(appendEdit(this.state, edit));
    } catch (error) {
      this.fail(error);
    }
  }
  remove(index: number): void {
    this.patch(removeEdit(this.state, index));
  }
  replaceEmpty(): void {
    if (!this.state.timeline || this.state.saving) return;
    this.patch({
      editable: true,
      draft: { base_rev: this.state.timeline.rev, edits: [] },
      dirty: true,
      notice: "将以完整空覆盖替换；原始事件不变",
    });
  }
  importFile(text: string): void {
    try {
      this.patch(importOverride(this.state, text));
    } catch (error) {
      this.fail(error);
    }
  }
  async save(): Promise<void> {
    if (
      !this.adapter ||
      !this.state.draft ||
      !this.state.editable ||
      !this.state.dirty ||
      this.state.saving
    )
      return;
    const generation = this.selection;
    ++this.refresh;
    const game = this.state.game;
    const document = decodeOverrides(this.state.draft);
    this.patch({ saving: true, error: "", notice: "" });
    let published = false;
    try {
      const revision = await this.adapter.save(
        game,
        document,
        this.selectionAbort.signal,
      );
      published = true;
      if (generation !== this.selection) return;
      if (revision !== document.base_rev + 1)
        throw new DirectorError("保存响应版本无效");
      this.patch({ savedFile: document });
      const timeline = await this.adapter.timeline(
        game,
        this.selectionAbort.signal,
      );
      if (generation !== this.selection) return;
      if (timeline.rev !== revision)
        throw new DirectorError("保存后时间轴版本不匹配");
      this.acceptTimeline(timeline);
      this.patch({
        saving: false,
        busy: false,
        savedFile: document,
        draft: { ...document, base_rev: revision },
        dirty: false,
        notice: `已保存并重新载入 · rev ${revision}`,
      });
    } catch (error) {
      if (generation !== this.selection) return;
      this.patch({ saving: false });
      this.fail(error);
      if (published)
        this.patch({
          editable: false,
          notice: "覆盖可能已发布；请重新载入核对，勿直接重试保存",
        });
    }
  }
}
