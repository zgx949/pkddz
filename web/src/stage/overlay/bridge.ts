/** Gemini msg_6bcad8f0652c: same-origin opener transfers Timeline, never credentials. */
import type { Timeline } from "../../shared/types";
import { immutableCopy } from "../../timeline/state";
import { isFiniteJson } from "./json-data";
import { identityKey, isStageTimeline, type TimelineIdentity,
  type TimelineLoader } from "./contracts";

export interface StageWindow {
  readonly location: Pick<Location, "origin">;
  readonly opener: Window | null;
  addEventListener(type: "message", listener: (event: MessageEvent) => void): void;
  removeEventListener(type: "message", listener: (event: MessageEvent) => void): void;
}

/** Instance memory only. A delivery cannot select a game or move the playhead. */
export function createTimelineBridge(host: StageWindow) {
  const cache = new Map<string, Timeline>();
  const waiting = new Map<string, Set<(timeline: Timeline) => void>>();
  const requested = new Set<string>();
  const cancellations = new Set<() => void>();
  let disposed = false;
  function ready(identity: TimelineIdentity | null): void {
    if (host.opener == null || host.opener.closed || disposed) return;
    host.opener.postMessage({
      type: "pkddz:stage:ready", version: 1,
      game_id: identity?.game_id ?? null,
      timeline_rev: identity?.timeline_rev ?? null,
    }, host.location.origin);
  }
  function receive(event: MessageEvent): void {
    if (disposed || host.opener == null || event.source !== host.opener
      || event.origin !== host.location.origin) return;
    const data: unknown = event.data;
    if (data === null || typeof data !== "object" || !isFiniteJson(data)) return;
    const keys = Object.keys(data).sort().join(",");
    if (keys !== "game_id,timeline,timeline_rev,type,version") return;
    const message = data as Record<string, unknown>;
    if (message.type !== "pkddz:stage:timeline" || message.version !== 1
      || !isStageTimeline(message.timeline)) return;
    const timeline = message.timeline;
    if (timeline.game_id !== message.game_id || timeline.rev !== message.timeline_rev) return;
    const key = identityKey({ game_id: timeline.game_id, timeline_rev: timeline.rev });
    const detached = immutableCopy(timeline);
    cache.set(key, detached);
    waiting.get(key)?.forEach((resolve) => resolve(detached));
    waiting.delete(key);
  }
  const load: TimelineLoader = (identity, signal) => {
    const key = identityKey(identity);
    const cached = cache.get(key);
    if (signal.aborted || disposed) return Promise.reject(new DOMException("Aborted", "AbortError"));
    if (cached !== undefined) return Promise.resolve(cached);
    return new Promise((resolve, reject) => {
      const listeners = waiting.get(key) ?? new Set<(timeline: Timeline) => void>();
      const done = (timeline: Timeline) => {
        signal.removeEventListener("abort", abort);
        cancellations.delete(abort);
        listeners.delete(done);
        resolve(timeline);
      };
      const abort = () => {
        signal.removeEventListener("abort", abort);
        cancellations.delete(abort);
        listeners.delete(done);
        if (!listeners.size) waiting.delete(key);
        reject(new DOMException("Aborted", "AbortError"));
      };
      listeners.add(done);
      waiting.set(key, listeners);
      signal.addEventListener("abort", abort, { once: true });
      cancellations.add(abort);
      if (!requested.has(key)) { requested.add(key); ready(identity); }
    });
  };
  host.addEventListener("message", receive);
  ready(null);
  return {
    load,
    ready: () => ready(null),
    dispose() {
      disposed = true;
      host.removeEventListener("message", receive);
      cancellations.forEach((cancel) => cancel());
      cache.clear(); waiting.clear(); requested.clear();
    },
  };
}
