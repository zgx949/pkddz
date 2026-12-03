/** Gemini 内部验收记录: private same-origin Timeline bootstrap only. */
import type { Timeline } from "../../shared/types";
import { decodeTimeline } from "../editor/contracts";

export interface StageTimelineSink {
  publish(timeline: Timeline): void;
  clear?(): void;
  dispose?(): void;
}
type Ready = {
  type: "pkddz:stage:ready";
  version: 1;
  game_id: string | null;
  timeline_rev: number | null;
};

function ready(value: unknown): value is Ready {
  if (!value || typeof value !== "object") return false;
  const row = value as Record<string, unknown>;
  if (Object.keys(row).sort().join(",") !== "game_id,timeline_rev,type,version")
    return false;
  if (row.type !== "pkddz:stage:ready" || row.version !== 1) return false;
  if (row.game_id === null || row.timeline_rev === null)
    return row.game_id === null && row.timeline_rev === null;
  return (
    typeof row.game_id === "string" &&
    row.game_id.length > 0 &&
    Number.isSafeInteger(row.timeline_rev) &&
    Number(row.timeline_rev) >= 1
  );
}

export class WindowStageSink implements StageTimelineSink {
  onReady?: () => void;
  private windows = new Set<Window>();
  private timeline: Timeline | null = null;
  private attached = false;
  constructor(private readonly host: Window = window) {}
  private attach(): void {
    if (!this.attached) {
      this.host.addEventListener("message", this.receive);
      this.attached = true;
    }
  }
  open(): boolean {
    this.attach();
    const child = this.host.open("/stage", "_blank");
    if (child === null) return false;
    this.prune();
    this.windows.add(child);
    return true;
  }
  publish(value: Timeline): void {
    this.attach();
    this.timeline = decodeTimeline(value);
    this.prune();
    this.windows.forEach((child) => this.deliver(child));
  }
  private prune(): void {
    this.windows.forEach((child) => {
      if (child.closed) this.windows.delete(child);
    });
  }
  private deliver(child: Window): void {
    const timeline = this.timeline;
    if (!timeline) return;
    child.postMessage(
      {
        type: "pkddz:stage:timeline",
        version: 1,
        game_id: timeline.game_id,
        timeline_rev: timeline.rev,
        timeline,
      },
      this.host.location.origin,
    );
  }
  private receive = (event: MessageEvent<unknown>): void => {
    this.prune();
    if (
      event.origin !== this.host.location.origin ||
      !this.windows.has(event.source as Window) ||
      !ready(event.data)
    )
      return;
    const timeline = this.timeline;
    if (!timeline) return;
    if (
      event.data.game_id !== null &&
      (event.data.game_id !== timeline.game_id ||
        event.data.timeline_rev !== timeline.rev)
    )
      return;
    this.deliver(event.source as Window);
    this.onReady?.();
  };
  clear(): void {
    this.timeline = null;
  }
  dispose(): void {
    this.host.removeEventListener("message", this.receive);
    this.attached = false;
    this.windows.clear();
    this.timeline = null;
  }
}
