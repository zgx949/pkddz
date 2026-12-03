/** Injected deterministic IO for stage tests, not production transport. */
import { vi } from "vitest";
import type { StageClock } from "../../../src/table/frame/clock";
import type { StageSocket } from "../../../src/table/frame/sync";
import type { PlayheadMessage } from "../../../src/shared/types";
import type { BackendSample } from "../../timeline/test-samples";
import rawSamples from "../../timeline/fixtures/backend-samples.json";

export const samples = rawSamples as unknown as Record<string, BackendSample>;
export function sample(name: string): BackendSample {
  const value = samples[name];
  if (value === undefined) throw new Error(`Missing sample ${name}`);
  return value;
}
export function timelineCopy(name = "base") {
  return structuredClone(sample(name).timeline);
}

export class TestClock implements StageClock {
  monotonic = 0;
  wall = 10000;
  next = 0;
  frames = new Map<number, () => void>();
  now = vi.fn(() => this.monotonic);
  epoch = vi.fn(() => this.wall);
  request = vi.fn((callback: () => void) => {
    const id = ++this.next; this.frames.set(id, callback); return id;
  });
  cancel = vi.fn((id: number) => { this.frames.delete(id); });
  advance(ms: number): void {
    this.monotonic += ms; this.wall += ms;
    const frames = [...this.frames.values()]; this.frames.clear();
    frames.forEach((callback) => callback());
  }
}
export class TestSocket implements StageSocket {
  listeners = new Map<string, Set<(event: MessageEvent) => void>>();
  addEventListener(type: string, callback: (event: MessageEvent) => void): void {
    const set = this.listeners.get(type) ?? new Set(); set.add(callback);
    this.listeners.set(type, set);
  }
  removeEventListener(type: string, callback: (event: MessageEvent) => void): void {
    this.listeners.get(type)?.delete(callback);
  }
  dispatchEvent(event: Event): void {
    this.listeners.get(event.type)?.forEach((callback) => callback(event as MessageEvent));
  }
  close = vi.fn();
  send = vi.fn();
  message(value: unknown): void {
    this.dispatchEvent(new MessageEvent("message", { data: JSON.stringify(value) }));
  }
}
export function playhead(patch: Partial<PlayheadMessage> = {}): PlayheadMessage {
  return { type: "playhead", game_id: "g_t29", timeline_rev: 1,
    t_ms: 0, sent_at: 10000, rate: 1, playing: false, ...patch };
}
export async function settled(): Promise<void> {
  for (let index = 0; index < 8; index += 1) await Promise.resolve();
}
export function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((done, fail) => { resolve = done; reject = fail; });
  return { promise, resolve, reject };
}
