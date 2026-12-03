/** Selection generations, fact generations and publication recovery are separate. */
import type {
  CameraPreset,
  Event,
  OverrideEdit,
  OverrideFile,
  Timeline,
} from "../../shared/types";
import type { DirectorAdapter, SyncConnection } from "./adapter";
import type { ClockSource } from "../preview/clock";
import {
  decodeTimeline,
  DirectorError,
  errorSummary,
} from "../editor/contracts";
import { appendEdit, importOverride, removeEdit } from "../editor/draft";
import { DirectorDocuments, retainCandidate } from "../editor/documents";
import { DirectorFacts } from "./facts";
import { initial, type DirectorSnapshot } from "../editor/model";
import { DirectorPlayback } from "../preview/playback";
import { DirectorPublisher } from "./publisher";
import type { StageTimelineSink } from "../preview/stage-sink";
export type { DirectorSnapshot } from "../editor/model";

import { freshTimeline, type ReadStamp } from "../editor/timeline-read";

export class DirectorController {
  private state = initial();
  private listeners = new Set<() => void>();
  private adapter: DirectorAdapter | null = null;
  private sync: SyncConnection | null = null;
  private session = 0;
  private selection = 0;
  private refresh = 0;
  private abort = new AbortController();
  private selectionAbort = new AbortController();
  private revisions = new Map<string, number>();
  private facts = new DirectorFacts("");
  private playback: DirectorPlayback;
  private documents = new DirectorDocuments();
  private publisher = new DirectorPublisher({
    read: () => this.state,
    patch: (update) => this.patch(update),
    fail: (error) => this.fail(error),
    stamp: () => this.stamp(),
    current: (stamp) => this.current(stamp),
    live: () => this.facts.liveVersion,
    fresh: (value, stamp) => this.fresh(value, stamp),
    accept: (value) => this.accept(value),
  });
  constructor(
    source?: ClockSource,
    private readonly sink?: StageTimelineSink,
  ) {
    this.playback = new DirectorPlayback({
      source,
      sink,
      read: this.snapshot,
      patch: (update) => this.patch(update),
      send: (message) => this.sync?.send(message),
    });
  }
  snapshot = (): DirectorSnapshot => this.state;
  subscribe = (callback: () => void): (() => void) => {
    this.listeners.add(callback);
    return () => this.listeners.delete(callback);
  };
  synchronize = (): void => {
    this.playback.broadcast(true);
  };
  private patch(update: Partial<DirectorSnapshot>): void {
    this.state = { ...this.state, ...update };
    const original = this.documents.remember(this.state);
    if (!this.state.documentKnown && !this.state.recoveryFile && original)
      this.state = { ...this.state, recoveryFile: original };
    if (this.facts.diagnostic) this.state.error = this.facts.diagnostic;
    this.listeners.forEach((listener) => listener());
  }
  private fail(error: unknown): void {
    this.patch({
      error: this.facts.diagnostic || errorSummary(error),
      notice: "",
    });
  }
  private stamp(revision?: number): ReadStamp {
    return {
      selection: this.selection,
      request: ++this.refresh,
      live: this.facts.liveVersion,
      revision,
    };
  }
  private current(stamp: ReadStamp): boolean {
    return stamp.selection === this.selection && stamp.request === this.refresh;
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
          if (connection === "connected") this.synchronize();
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
      if (session !== this.session) return;
      this.sync?.close();
      this.sync = null;
      this.patch({ busy: false, connection: "failed" });
      this.fail(error);
    }
  }
  disconnect = (): void => {
    this.playback.dispose();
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
    this.facts = new DirectorFacts("");
    this.patch({ ...initial(), rate: this.state.rate });
  };
  dispose = (): void => {
    this.disconnect();
    this.listeners.clear();
    this.sink?.dispose?.();
  };
  private resetSelection(game = ""): number {
    this.playback.reset();
    this.selection++;
    this.refresh++;
    this.selectionAbort.abort();
    this.selectionAbort = new AbortController();
    this.facts = new DirectorFacts(game);
    const { connection, tracks, games, track, rate } = this.state;
    this.patch({
      ...initial(), connection, tracks, games, track, rate, game,
      ...this.documents.restore(game),
      ...this.publisher.ledger.project(game),
    });
    return this.selection;
  }
  async selectTrack(track: string): Promise<void> {
    if (!this.adapter) return;
    const generation = this.resetSelection();
    this.patch({ track, games: [], busy: true });
    try {
      const games = await this.adapter.games(track, this.selectionAbort.signal);
      if (generation === this.selection) this.patch({ games, busy: false });
    } catch (error) {
      if (generation === this.selection) {
        this.patch({ busy: false });
        this.fail(error);
      }
    }
  }
  async load(game: string): Promise<void> {
    if (!this.adapter || !game) return;
    this.resetSelection(game);
    const stamp = this.stamp();
    stamp.initial = true;
    this.patch({ busy: true });
    try {
      const [events, candidate] = await Promise.all([
        this.adapter.events(game, this.selectionAbort.signal),
        this.adapter.timeline(game, this.selectionAbort.signal),
      ]);
      if (!this.current(stamp)) return;
      this.facts.merge(events);
      this.patch({ events: this.facts.snapshot() });
      const timeline = await this.fresh(candidate, stamp);
      if (!timeline) return;
      const document = this.publisher.ledger.afterRead(this.state, timeline, this.selection);
      this.accept(timeline);
      this.patch({ ...document, busy: false });
    } catch (error) {
      if (this.current(stamp)) {
        this.patch({ busy: false, events: this.facts.snapshot() });
        this.fail(error);
      }
    }
  }
  private validate(value: Timeline, revision?: number): Timeline {
    const timeline = decodeTimeline(value);
    if (timeline.game_id !== this.state.game)
      throw new DirectorError("时间轴局号不匹配");
    if (timeline.rev < (this.revisions.get(timeline.game_id) ?? 1))
      throw new DirectorError("收到旧版本时间轴，已拒绝");
    const acknowledged = this.publisher.ledger.get(timeline.game_id)?.confirmedRev;
    if (acknowledged && timeline.rev < acknowledged)
      throw new DirectorError("时间轴尚未达到已确认发布版本，继续只读核查");
    if (revision !== undefined && timeline.rev !== revision)
      throw new DirectorError("保存后时间轴版本不匹配");
    return timeline;
  }
  private fresh(value: Timeline, stamp: ReadStamp): Promise<Timeline | null> {
    return freshTimeline(value, stamp, {
      current: (read) => this.current(read),
      live: () => this.facts.liveVersion,
      frontier: () => this.facts.presentationSeq(),
      validate: (timeline, revision) => this.validate(timeline, revision),
      next: () =>
        this.adapter!.timeline(this.state.game, this.selectionAbort.signal),
    });
  }
  private accept(timeline: Timeline): void {
    this.revisions.set(timeline.game_id, timeline.rev);
    this.playback.accept(timeline);
    this.patch({ error: this.facts.diagnostic });
  }
  async reload(): Promise<void> {
    if (
      !this.adapter ||
      !this.state.game ||
      this.state.saving ||
      this.facts.loading
    )
      return;
    const stamp = this.stamp();
    const game = this.state.game;
    this.patch({ busy: true, error: this.facts.diagnostic, notice: "" });
    try {
      const candidate = await this.adapter.timeline(
        game,
        this.selectionAbort.signal,
      );
      const timeline = await this.fresh(candidate, stamp);
      if (!timeline) return;
      const document = this.publisher.ledger.afterRead(this.state, timeline, this.selection);
      this.accept(timeline);
      this.patch({ ...document, busy: false });
    } catch (error) {
      if (this.current(stamp)) {
        this.patch({ busy: false });
        this.fail(error);
      }
    }
  }
  private async receive(event: Event): Promise<void> {
    if (event.game_id !== this.state.game) return;
    try {
      const changed = this.facts.live(event);
      this.patch({
        events: this.facts.snapshot(),
        error: this.facts.diagnostic,
      });
      if (
        changed &&
        !this.facts.loading &&
        !this.state.busy &&
        !this.state.saving
      )
        await this.reload();
    } catch (error) {
      this.patch({ events: this.facts.snapshot() });
      this.fail(error);
    }
  }

  play = (): void => {
    this.playback.play();
  };
  seek = (time: number): void => {
    this.playback.seek(time);
  };
  speed = (rate: number): void => {
    this.playback.speed(rate);
  };
  camera = (camera: CameraPreset | null): void => {
    this.playback.camera(camera);
  };
  jump = (seq: number): void => {
    this.playback.jump(seq);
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
    if (!this.state.timeline || this.state.saving || this.state.publicationBarrier)
      return;
    const draft = { base_rev: this.state.timeline.rev, edits: [] };
    this.patch({
      editable: true,
      documentKnown: true,
      draft,
      retainedCandidate: retainCandidate(draft),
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
  restoreRecovery(): void {
    if (
      !this.state.recoveryFile ||
      !this.state.timeline ||
      this.state.publication
    )
      return;
    this.restoreDocument(this.state.recoveryFile);
  }
  restoreCandidate(): void {
    if (!this.state.retainedCandidate) return;
    this.restoreDocument(this.state.retainedCandidate);
  }
  private restoreDocument(document: OverrideFile): void {
    if (!this.state.timeline || this.state.saving || this.state.publication)
      return;
    try {
      const update = importOverride(this.state, JSON.stringify({
        ...document, base_rev: this.state.timeline.rev,
      }));
      this.patch({
        ...update,
        retainedCandidate: this.state.retainedCandidate ?? update.retainedCandidate,
        notice: `已显式将 base ${document.base_rev} 文件载入为 rev ${this.state.timeline.rev} 完整替换草稿；尚未保存，发布屏障不变`,
      });
    } catch (error) {
      this.fail(error);
    }
  }
  async save(): Promise<void> {
    if (this.adapter)
      await this.publisher.save(this.adapter, this.selectionAbort.signal);
  }
}
