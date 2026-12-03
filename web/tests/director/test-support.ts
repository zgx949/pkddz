/** Deterministic IO doubles; expectations live in tests, not these adapters. */
import { vi } from "vitest";
import type { Event, OverrideFile, Timeline } from "../../src/shared/types";
import type { DirectorAdapter, DirectorCommand, SyncHandlers } from "../../src/director/session/adapter";
import type { ClockSource } from "../../src/director/preview/clock";
import { decodeEvents, decodeOverrides, decodeTimeline } from "../../src/director/editor/contracts";
import raw from "./fixtures/bot-replay.json";

export const sample = {
  timeline: decodeTimeline(raw.timeline),
  combined: decodeTimeline(raw.combined),
  events: decodeEvents(raw.events, raw.timeline.game_id),
  document: decodeOverrides(raw.overrides),
  singles: raw.singles,
  hash: raw.event_sha256,
  jsonl: raw.event_jsonl,
};
export class TestClock implements ClockSource {
  value = 100;
  callbacks = new Map<number, () => void>();
  private next = 0;
  now = () => this.value;
  utc = () => 1764288000000 + this.value;
  request = (callback: () => void) => {
    const handle = ++this.next;
    this.callbacks.set(handle, callback);
    return handle;
  };
  cancel = (handle: number) => {
    this.callbacks.delete(handle);
  };
  advance(milliseconds: number): void {
    this.value += milliseconds;
    const callbacks = [...this.callbacks.values()];
    this.callbacks.clear();
    callbacks.forEach((callback) => callback());
  }
}
export class TestAdapter implements DirectorAdapter {
  current: Timeline = structuredClone(sample.timeline);
  readonly sent: DirectorCommand[] = [];
  handlers: SyncHandlers | null = null;
  closed = false;
  tracks = vi.fn(async () => [
    { id: "t30", name: "本机 Bot 回放", total: 1, finished: 1 },
  ]);
  games = vi.fn(async () => [
    { id: sample.timeline.game_id, status: "FINISHED" },
  ]);
  events = vi.fn(
    async (_game: string, _signal: AbortSignal): Promise<Event[]> =>
      structuredClone(sample.events),
  );
  timeline = vi.fn(
    async (_game: string, _signal: AbortSignal): Promise<Timeline> =>
      structuredClone(this.current),
  );
  save = vi.fn(
    async (
      _game: string,
      document: OverrideFile,
      _signal: AbortSignal,
    ): Promise<number> => {
      const canonical = (file: OverrideFile) =>
        JSON.stringify([
          file.base_rev,
          file.edits.map((edit) => Object.entries(edit).sort()),
        ]);
      if (canonical(document) !== canonical(sample.document))
        throw new Error("Fixture accepts exact six edits only");
      this.current = structuredClone(sample.combined);
      return this.current.rev;
    },
  );
  connect(handlers: SyncHandlers) {
    this.handlers = handlers;
    handlers.status("connected");
    return {
      send: (message: DirectorCommand) => {
        this.sent.push(structuredClone(message));
      },
      close: () => {
        this.closed = true;
      },
    };
  }
}
export function deferred<Value>() {
  let resolve!: (value: Value) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<Value>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}
