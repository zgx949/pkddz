/** Selection generations, fact generations and publication recovery are separate. */
import type {
  CameraPreset,
  Event,
  OverrideEdit,
  OverrideFile,
  Timeline,
} from "../shared/types";
import type { DirectorAdapter, SyncConnection } from "./adapter";
import type { ClockSource } from "./clock";
import {
  decodeOverrides,
  decodeTimeline,
  DirectorError,
  errorSummary,
} from "./contracts";
import { appendEdit, importOverride, removeEdit } from "./draft";
import { DirectorFacts } from "./facts";
import { publicationUncertain } from "./http";
import { initial, type DirectorSnapshot } from "./model";
import { DirectorPlayback } from "./playback";
import { canPublish, documentAfterRead } from "./publication";
import type { StageTimelineSink } from "./stage-sink";
export type { DirectorSnapshot } from "./model";

import { freshTimeline, type ReadStamp } from "./timeline-read";

interface SaveAttempt {
  stamp: ReadStamp;
  document: OverrideFile;
  confirmedRev: number | null;
}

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
    this.patch({ ...initial(), connection, tracks, games, track, rate, game });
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
      this.accept(timeline);
      this.patch({
        busy: false,
        editable: timeline.rev === 1,
        documentKnown: timeline.rev === 1,
        draft: { base_rev: timeline.rev, edits: [] },
      });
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
      const document = documentAfterRead(this.state, timeline);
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
    if (!this.state.timeline || this.state.saving || this.state.publication)
      return;
    this.patch({
      editable: true,
      documentKnown: true,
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
  restoreRecovery(): void {
    if (
      !this.state.recoveryFile ||
      !this.state.timeline ||
      this.state.publication
    )
      return;
    this.importFile(
      JSON.stringify({
        ...this.state.recoveryFile,
        base_rev: this.state.timeline.rev,
      }),
    );
  }
  private async verifySave(
    attempt: SaveAttempt,
    revision: number,
  ): Promise<void> {
    const { stamp, document } = attempt;
    this.patch({ savedFile: document });
    stamp.revision = revision;
    stamp.live = this.facts.liveVersion;
    const candidate = await this.adapter!.timeline(
      this.state.game,
      this.selectionAbort.signal,
    );
    const timeline = await this.fresh(candidate, stamp);
    if (!timeline) return;
    this.accept(timeline);
    this.patch({
      saving: false,
      busy: false,
      documentKnown: true,
      savedFile: document,
      draft: { ...document, base_rev: revision },
      dirty: false,
      recoveryFile: null,
      notice: `已保存并重新载入 · rev ${revision}`,
    });
  }
  private failSave(error: unknown, attempt: SaveAttempt): void {
    this.patch({ saving: false });
    this.fail(error);
    const { document, confirmedRev } = attempt;
    if (confirmedRev !== null || publicationUncertain(error))
      this.patch({
        editable: false,
        publication: { document, confirmedRev },
        notice:
          confirmedRev !== null
            ? "覆盖可能已发布；请重新载入核对，勿直接重试保存"
            : "",
      });
  }
  async save(): Promise<void> {
    if (!this.adapter || !this.state.draft || !canPublish(this.state)) return;
    const attempt: SaveAttempt = {
      stamp: this.stamp(),
      document: decodeOverrides(this.state.draft),
      confirmedRev: null,
    };
    this.patch({ saving: true, error: this.facts.diagnostic, notice: "" });
    try {
      const revision = await this.adapter.save(
        this.state.game,
        attempt.document,
        this.selectionAbort.signal,
      );
      if (!this.current(attempt.stamp)) return;
      if (
        !Number.isSafeInteger(revision) ||
        revision !== attempt.document.base_rev + 1
      )
        throw new DirectorError("保存响应版本无效", "uncertain");
      attempt.confirmedRev = revision;
      await this.verifySave(attempt, revision);
    } catch (error) {
      if (this.current(attempt.stamp)) this.failSave(error, attempt);
    }
  }
}
