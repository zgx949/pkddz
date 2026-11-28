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

type TimelineListener = (identity: Readonly<TimelineIdentity>, timeline: Timeline) => void;

/** rev identifies override publication; event_seq identifies the fact prefix. */
function maxEventSeq(timeline: Timeline): number {
  return timeline.clips.reduce((maximum, clip) => Math.max(maximum, clip.event_seq), -1);
}

/** JSON object key order is irrelevant; array order and every own field matter. */
function sameStructure(left: unknown, right: unknown): boolean {
  if (left === right) return true;
  if (left === null || right === null || typeof left !== "object"
    || typeof right !== "object" || Array.isArray(left) !== Array.isArray(right)) return false;
  const keys = Object.keys(left);
  const incoming = left as Record<string, unknown>;
  const current = right as Record<string, unknown>;
  return keys.length === Object.keys(right).length && keys.every((key) =>
    Object.hasOwn(current, key) && sameStructure(incoming[key], current[key]));
}

/** Reject late prefixes and exact repeats at both the cache and active snapshot. */
export function hasTimelineUpdate(incoming: Timeline, current: Timeline): boolean {
  const incomingSeq = maxEventSeq(incoming);
  const currentSeq = maxEventSeq(current);
  if (incomingSeq < currentSeq) return false;
  return incomingSeq > currentSeq || !sameStructure(incoming, current);
}

/** Own one opener cache, its pending loads, and its fact subscribers. */
class TimelineBridge {
  private cache = new Map<string, Timeline>();
  private waiting = new Map<string, Set<(timeline: Timeline) => void>>();
  private requested = new Set<string>();
  private cancellations = new Set<() => void>();
  private listeners = new Set<TimelineListener>();
  private disposed = false;
  constructor(private host: StageWindow) {
    host.addEventListener("message", this.receive);
    this.request(null);
  }
  private request(identity: TimelineIdentity | null): void {
    const host = this.host;
    if (host.opener == null || host.opener.closed || this.disposed) return;
    host.opener.postMessage({
      type: "pkddz:stage:ready", version: 1,
      game_id: identity?.game_id ?? null,
      timeline_rev: identity?.timeline_rev ?? null,
    }, host.location.origin);
  }
  private receive = (event: MessageEvent): void => {
    const host = this.host;
    if (this.disposed || host.opener == null || event.source !== host.opener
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
    const identity = { game_id: timeline.game_id, timeline_rev: timeline.rev };
    const key = identityKey(identity);
    const cached = this.cache.get(key);
    if (cached !== undefined && !hasTimelineUpdate(timeline, cached)) return;
    const detached = immutableCopy(timeline);
    this.cache.set(key, detached);
    this.waiting.get(key)?.forEach((resolve) => resolve(detached));
    this.waiting.delete(key);
    this.listeners.forEach((listener) => listener(identity, detached));
  };
  /** Return only the exact requested pair, or wait until delivery/abort/disposal. */
  load: TimelineLoader = (identity, signal) => {
    const key = identityKey(identity);
    const cached = this.cache.get(key);
    if (signal.aborted || this.disposed) return Promise.reject(new DOMException("Aborted", "AbortError"));
    if (cached !== undefined) return Promise.resolve(cached);
    return this.wait(identity, signal);
  };
  /** Read accepted facts without requesting, selecting, or notifying subscribers. */
  latest = (identity: Readonly<TimelineIdentity>): Timeline | undefined => {
    if (this.disposed) return undefined;
    return this.cache.get(identityKey(identity));
  };
  private wait(identity: Readonly<TimelineIdentity>, signal: AbortSignal): Promise<Timeline> {
    const key = identityKey(identity);
    return new Promise((resolve, reject) => {
      const listeners = this.waiting.get(key) ?? new Set<(timeline: Timeline) => void>();
      const done = (timeline: Timeline) => {
        signal.removeEventListener("abort", abort);
        this.cancellations.delete(abort);
        listeners.delete(done);
        resolve(timeline);
      };
      const abort = () => {
        signal.removeEventListener("abort", abort);
        this.cancellations.delete(abort);
        listeners.delete(done);
        if (!listeners.size) this.waiting.delete(key);
        reject(new DOMException("Aborted", "AbortError"));
      };
      listeners.add(done);
      this.waiting.set(key, listeners);
      signal.addEventListener("abort", abort, { once: true });
      this.cancellations.add(abort);
      if (!this.requested.has(key)) { this.requested.add(key); this.request(identity); }
    });
  }
  /** Reannounce after the receive socket opens, without changing selection. */
  ready = (): void => { this.request(null); };
  /** Listen for accepted facts until the returned release function or disposal. */
  subscribe = (listener: TimelineListener): (() => void) => {
    if (!this.disposed) this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  };
  /** Release all instance listeners, pending requests and immutable cache entries. */
  dispose = (): void => {
    if (this.disposed) return;
    this.disposed = true;
    this.host.removeEventListener("message", this.receive);
    this.cancellations.forEach((cancel) => cancel());
    this.listeners.clear();
    this.cache.clear(); this.waiting.clear(); this.requested.clear();
  };
}

/** Instance memory only. A delivery cannot select a game or move the playhead. */
export function createTimelineBridge(host: StageWindow) {
  return new TimelineBridge(host);
}
