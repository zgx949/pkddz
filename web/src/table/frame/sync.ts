/** Frozen role=stage receiver: no send method, event subscription, or credentials. */
import type { CameraPreset, Timeline } from "../../shared/types";
import { evaluate, type StageState } from "../../timeline/evaluate";
import { immutableCopy } from "../../timeline/state";
import { hasTimelineUpdate } from "../overlay/bridge";
import { browserClock, PresentationClock, type StageClock } from "./clock";
import { decodeStageMessage, identityKey, isStageTimeline,
  type TimelineIdentity, type TimelineLoader } from "../overlay/contracts";

export interface StageSocket {
  addEventListener(type: "message", callback: (event: MessageEvent) => void): void;
  addEventListener(type: "open" | "close" | "error", callback: () => void): void;
  removeEventListener(type: "message", callback: (event: MessageEvent) => void): void;
  removeEventListener(type: "open" | "close" | "error", callback: () => void): void;
  close(): void;
}
export type SocketFactory = () => StageSocket | null;
export interface StageSnapshot {
  readonly timeline: Timeline | null;
  readonly state: StageState | null;
  readonly identity: Readonly<TimelineIdentity> | null;
  readonly cameraOverride: CameraPreset | null;
  readonly playing: boolean;
  readonly status: "waiting" | "loading" | "ready" | "disconnected" | "load-error";
}
export interface StageSyncOptions {
  readonly render: boolean;
  readonly loader: TimelineLoader;
  readonly latest?: (identity: Readonly<TimelineIdentity>) => Timeline | undefined;
  readonly socket?: SocketFactory;
  readonly clock?: StageClock;
  readonly onOpen?: () => void;
}

/** Same-origin local-only URL; Q019 Origin/peer authorization stays on the server. */
export function localStageSocket(location: Location): StageSocket | null {
  if (!["localhost", "127.0.0.1", "[::1]", "::1"].includes(location.hostname)
    || !["http:", "https:"].includes(location.protocol)) return null;
  const url = new URL("/ws/sync", location.origin);
  url.protocol = "ws:";
  if (location.protocol === "https:") url.protocol = "wss:";
  url.searchParams.set("role", "stage");
  return new WebSocket(url, "pkddz-sync.v1");
}

export class StageSync {
  private snapshot: StageSnapshot = {
    timeline: null, state: null, identity: null, cameraOverride: null,
    playing: false, status: "waiting",
  };
  private listeners = new Set<() => void>();
  private clock: StageClock;
  private playhead: PresentationClock;
  private socket: StageSocket | null = null;
  private frame: number | null = null;
  private pending: AbortController | null = null;
  private generation = 0;
  private lastSent = -1;
  private lastPlayhead = "";
  private disconnected = false;
  private disposed = false;
  constructor(private options: StageSyncOptions) {
    this.clock = options.clock ?? browserClock;
    this.playhead = new PresentationClock(this.clock, options.render);
  }
  getSnapshot = (): StageSnapshot => this.snapshot;
  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  };
  /** Refresh facts only for the WS-selected pair, without recalibrating playback. */
  refresh(timeline: Timeline): void {
    const current = this.snapshot;
    if (this.disposed || this.disconnected || current.status !== "ready"
      || current.identity === null || current.timeline === null) return;
    if (!isStageTimeline(timeline) || timeline.game_id !== current.identity.game_id
      || timeline.rev !== current.identity.timeline_rev) return;
    if (!hasTimelineUpdate(timeline, current.timeline)) return;
    this.snapshot = { ...current, timeline: immutableCopy(timeline) };
    this.draw();
  }
  start(): void {
    if (this.disposed || this.disconnected || this.socket !== null) return;
    this.socket = this.options.socket?.() ?? null;
    this.socket?.addEventListener("message", this.receive);
    this.socket?.addEventListener("open", this.open);
    this.socket?.addEventListener("close", this.disconnect);
    this.socket?.addEventListener("error", this.disconnect);
  }
  private open = (): void => {
    if (!this.disposed && !this.disconnected) this.options.onOpen?.();
  };
  private publish(patch: Partial<StageSnapshot>): void {
    if (this.disposed) return;
    this.snapshot = { ...this.snapshot, ...patch };
    this.listeners.forEach((listener) => listener());
  }
  private draw = (): void => {
    if (this.disposed) return;
    const timeline = this.snapshot.timeline;
    if (timeline !== null) this.publish({ state: evaluate(timeline, this.playhead.time()) });
  };
  private stopFrame(): void {
    if (this.frame !== null) this.clock.cancel(this.frame);
    this.frame = null;
  }
  private animate = (): void => {
    if (this.disposed || this.disconnected) return;
    this.frame = null;
    this.draw();
    this.schedule();
  };
  private schedule(): void {
    if (this.options.render || !this.snapshot.playing || this.disposed || this.disconnected
      || this.frame !== null || this.snapshot.timeline === null) return;
    if ((this.snapshot.state?.timeMs ?? 0) >= this.snapshot.timeline.duration_ms) return;
    this.frame = this.clock.request(this.animate);
  }
  private select(identity: TimelineIdentity): void {
    this.pending?.abort(); this.stopFrame();
    const pending = new AbortController();
    this.pending = pending;
    const generation = ++this.generation;
    this.lastSent = -1; this.lastPlayhead = ""; this.playhead.reset();
    this.publish({ identity: { ...identity }, timeline: null, state: null,
      cameraOverride: null, playing: false, status: "loading" });
    Promise.resolve().then(() => this.options.loader(identity, pending.signal))
      .then((timeline) => {
        if (this.disposed || pending.signal.aborted || generation !== this.generation) return;
        if (!isStageTimeline(timeline) || timeline.game_id !== identity.game_id
          || timeline.rev !== identity.timeline_rev) throw new Error("Mismatched Timeline");
        // Deliveries accepted while loading must catch up before the first ready.
        const cached = this.options.latest?.(identity);
        if (cached !== undefined && isStageTimeline(cached)
          && cached.game_id === identity.game_id && cached.rev === identity.timeline_rev
          && hasTimelineUpdate(cached, timeline)) timeline = cached;
        this.publish({ timeline: immutableCopy(timeline),
          status: this.disconnected ? "disconnected" : "ready" });
        this.draw(); this.schedule();
      }).catch(() => {
        if (this.disposed || pending.signal.aborted || generation !== this.generation) return;
        this.publish({ status: "load-error", playing: false });
        this.stopFrame();
      });
  }
  receive = (event: MessageEvent): void => {
    if (this.disposed || this.disconnected) return;
    const message = decodeStageMessage(event.data);
    if (message === null) return;
    if (message.type === "camera_override") {
      if (this.snapshot.identity !== null) this.publish({ cameraOverride: message.camera });
      return;
    }
    const current = this.snapshot.identity;
    const target = { game_id: message.game_id, timeline_rev: message.timeline_rev };
    if (message.type === "load") {
      if (current !== null && identityKey(current) === identityKey(target)
        && this.snapshot.status !== "load-error") return;
      // Only explicit load selects a different game. Load may deliberately revisit a rev.
      this.select(target);
      return;
    }
    if (current !== null && (current.game_id !== target.game_id
      || target.timeline_rev < current.timeline_rev)) return;
    if (current === null || identityKey(current) !== identityKey(target)) this.select(target);
    const fingerprint = JSON.stringify(message);
    if (message.sent_at < this.lastSent || fingerprint === this.lastPlayhead) return;
    this.lastPlayhead = fingerprint;
    this.lastSent = message.sent_at;
    this.playhead.calibrate(message);
    this.publish({ playing: message.playing });
    if (!message.playing) this.stopFrame();
    this.draw(); this.schedule();
  };
  /** Trusted render assembly only; throws instead of pretending an unloaded seek worked. */
  seek = (time: number): void => {
    if (!this.options.render) throw new Error("Explicit seek requires render mode");
    if (this.snapshot.timeline === null) throw new Error("Timeline is not loaded");
    this.playhead.seek(time); this.draw();
  };
  private disconnect = (): void => {
    if (this.disposed || this.disconnected) return;
    this.disconnected = true;
    this.releaseSocket();
    this.playhead.freeze(); this.stopFrame(); this.draw();
    this.publish({ playing: false, status: "disconnected" });
  };
  dispose(): void {
    if (this.disposed) return;
    this.disposed = true; this.pending?.abort(); this.stopFrame();
    this.releaseSocket(); this.listeners.clear();
  }
  private releaseSocket(): void {
    const socket = this.socket;
    this.socket = null;
    socket?.removeEventListener("message", this.receive);
    socket?.removeEventListener("open", this.open);
    socket?.removeEventListener("close", this.disconnect);
    socket?.removeEventListener("error", this.disconnect);
    socket?.close();
  }
}
