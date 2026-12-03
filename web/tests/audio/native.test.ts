/** Native readiness uses the real adapter and controlled device clock, never sleep. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createStageAudio } from "../../src/audio/controller";
import { createBrowserAudio } from "../../src/audio/transport/native";
import { click, deferred, settle } from "./test-support";
import { AUDIO_FAILURE } from "../../src/audio/types";

class FakeSource {
  onended: (() => void) | null = null;
  type = "sine";
  frequency = { setValueAtTime: vi.fn(), exponentialRampToValueAtTime: vi.fn() };
  connect = vi.fn();
  disconnect = vi.fn();
  start = vi.fn();
  stop = vi.fn();
}
class FakeContext extends EventTarget {
  currentTime = 0;
  state = "suspended";
  destination = {};
  task = deferred<void>();
  listeners = new Set<EventListenerOrEventListenerObject>();
  sources: FakeSource[] = [];
  resume = vi.fn(() => this.task.promise);
  close = vi.fn(async () => { this.change("closed"); });
  createOscillator = vi.fn(() => {
    const source = new FakeSource(); this.sources.push(source); return source;
  });
  createGain = vi.fn(() => ({ connect: vi.fn(), disconnect: vi.fn(), gain: {
    setValueAtTime: vi.fn(), linearRampToValueAtTime: vi.fn(),
    exponentialRampToValueAtTime: vi.fn(),
  } }));
  override addEventListener(type: string,
    callback: EventListenerOrEventListenerObject | null,
    options?: boolean | AddEventListenerOptions): void {
    if (type === "statechange" && callback) this.listeners.add(callback);
    super.addEventListener(type, callback, options);
  }
  override removeEventListener(type: string,
    callback: EventListenerOrEventListenerObject | null,
    options?: boolean | EventListenerOptions): void {
    if (type === "statechange" && callback) this.listeners.delete(callback);
    super.removeEventListener(type, callback, options);
  }
  change(state: string): void {
    this.state = state; this.dispatchEvent(new Event("statechange"));
  }
}
let contexts: FakeContext[] = [];
beforeEach(() => {
  vi.useFakeTimers(); contexts = [];
  vi.stubGlobal("AudioContext", class extends FakeContext {
    constructor() { super(); contexts.push(this); }
  });
});
afterEach(() => {
  expect(vi.getTimerCount()).toBe(0);
  expect(contexts.every((context) => context.listeners.size === 0)).toBe(true);
  vi.useRealTimers(); vi.unstubAllGlobals();
});
function adapter(time = 0) {
  const runtime = createBrowserAudio();
  const context = contexts.at(-1)!; context.currentTime = time;
  return { runtime, context };
}
async function nativeDone(context: FakeContext): Promise<void> {
  context.change("running"); context.task.resolve(); await settle();
}
function outcome(task: Promise<void>) {
  const success = vi.fn(); const failure = vi.fn();
  void task.then(success, failure);
  return { success, failure };
}

describe("native rendering-clock readiness", () => {
  it.each([0, 7])("waits for advancement from frozen baseline %s", async (baseline) => {
    const { runtime, context } = adapter(baseline);
    const result = outcome(runtime.resume()); await nativeDone(context);
    await vi.advanceTimersByTimeAsync(1000);
    expect(result.success).not.toHaveBeenCalled();
    expect(context.listeners.size).toBe(1); expect(vi.getTimerCount()).toBe(2);
    context.currentTime = baseline + .01;
    await vi.advanceTimersByTimeAsync(20);
    expect(result.success).toHaveBeenCalledOnce();
    expect(result.failure).not.toHaveBeenCalled();
  });
  it("succeeds immediately when native completion already advanced the clock",
    async () => {
      const { runtime, context } = adapter(4);
      context.resume.mockImplementation(() => {
        context.currentTime = 4.001; context.change("running");
        return Promise.resolve();
      });
      const before = Date.now(); await runtime.resume();
      expect(Date.now()).toBe(before);
      expect(context.resume).toHaveBeenCalledOnce();
    });
  it("does not mistake initial suspended input for an interruption", async () => {
    const { runtime, context } = adapter();
    const result = outcome(runtime.resume());
    await vi.advanceTimersByTimeAsync(100);
    expect(result.failure).not.toHaveBeenCalled();
    context.currentTime = .01; await nativeDone(context);
    expect(result.success).toHaveBeenCalledOnce();
  });
  it("requires both native completion and clock advancement", async () => {
    const { runtime, context } = adapter();
    const result = outcome(runtime.resume());
    context.currentTime = .02; context.change("running");
    await vi.advanceTimersByTimeAsync(100);
    expect(result.success).not.toHaveBeenCalled();
    context.task.resolve(); await settle();
    expect(result.success).toHaveBeenCalledOnce();
  });
  it.each([NaN, Infinity, -Infinity])("rejects nonfinite baseline %s", async (time) => {
    const { runtime, context } = adapter(time);
    await expect(runtime.resume()).rejects.toThrow("resume unavailable");
    expect(context.resume).not.toHaveBeenCalled();
  });
  it.each([NaN, Infinity, -Infinity])("rejects nonfinite sample %s", async (time) => {
    const { runtime, context } = adapter();
    const task = runtime.resume(); const result = outcome(task);
    await nativeDone(context); context.currentTime = time;
    await vi.advanceTimersByTimeAsync(20);
    expect(result.failure).toHaveBeenCalledOnce();
    expect(result.success).not.toHaveBeenCalled();
  });
  it("rejects a native rejection without leaking its private message", async () => {
    const { runtime, context } = adapter();
    const task = runtime.resume(); const result = outcome(task);
    context.task.reject(new Error("private URL and secret")); await settle();
    await expect(task).rejects.toThrow("Local audio resume unavailable");
    expect(result.failure).toHaveBeenCalledOnce();
  });
  it("cleans up when the native call throws synchronously", async () => {
    const { runtime, context } = adapter();
    context.resume.mockImplementation(() => { throw new Error("private"); });
    await expect(runtime.resume()).rejects.toThrow("resume unavailable");
  });
  it.each(["native-pending", "clock-frozen"])(
    "hard-bounds %s by 5000ms from invocation", async (kind) => {
      const { runtime, context } = adapter(7);
      const task = runtime.resume(); const result = outcome(task);
      if (kind === "clock-frozen") await nativeDone(context);
      await vi.advanceTimersByTimeAsync(4999);
      expect(result.failure).not.toHaveBeenCalled();
      await vi.advanceTimersByTimeAsync(1);
      expect(result.failure).toHaveBeenCalledOnce();
      expect(result.success).not.toHaveBeenCalled();
    },
  );
  it("bounds native suspension even when its running clock has advanced", async () => {
    const { runtime, context } = adapter();
    const result = outcome(runtime.resume());
    context.currentTime = 1; context.change("running");
    await vi.advanceTimersByTimeAsync(5000);
    expect(result.failure).toHaveBeenCalledOnce();
  });
  it.each(["suspended", "interrupted", "closed"])(
    "rejects readiness statechange to %s without waiting for a poll", async (state) => {
      const { runtime, context } = adapter();
      const result = outcome(runtime.resume()); await nativeDone(context);
      context.change(state); await settle();
      expect(result.failure).toHaveBeenCalledOnce();
      expect(result.success).not.toHaveBeenCalled();
    },
  );
  it("rejects leaving running while native completion is still pending", async () => {
    const { runtime, context } = adapter();
    const result = outcome(runtime.resume());
    context.change("running"); context.change("suspended"); await settle();
    expect(result.failure).toHaveBeenCalledOnce();
    context.task.resolve(); await settle();
    expect(result.success).not.toHaveBeenCalled();
  });
  it("also detects interruption without a delivered statechange event", async () => {
    const { runtime, context } = adapter();
    const result = outcome(runtime.resume()); await nativeDone(context);
    context.state = "suspended"; await vi.advanceTimersByTimeAsync(20);
    expect(result.failure).toHaveBeenCalledOnce();
  });
  it("shares the exact in-flight promise and owns one native call", async () => {
    const { runtime, context } = adapter();
    const first = runtime.resume(); const second = runtime.resume();
    expect(second).toBe(first); expect(context.resume).toHaveBeenCalledOnce();
    expect(vi.getTimerCount()).toBe(2); expect(context.listeners.size).toBe(1);
    context.currentTime = .01; await nativeDone(context); await first;
  });
  it("cancels before stopping registered nodes and closing the context", async () => {
    const { runtime, context } = adapter();
    runtime.cue("tick", .5, 1);
    const result = outcome(runtime.resume());
    context.sources.forEach((source) => source.stop.mockImplementation(() => {
      expect(vi.getTimerCount()).toBe(0); expect(context.listeners.size).toBe(0);
    }));
    await runtime.close(); await settle();
    expect(result.failure).toHaveBeenCalledOnce();
    expect(context.sources.every((source) => source.disconnect.mock.calls.length > 0))
      .toBe(true);
    expect(context.close).toHaveBeenCalledOnce();
  });
  it("rejects already closed contexts without calling native resume", async () => {
    const { runtime, context } = adapter(); context.state = "closed";
    await expect(runtime.resume()).rejects.toThrow("context closed");
    await runtime.close(); expect(context.resume).not.toHaveBeenCalled();
    expect(context.close).not.toHaveBeenCalled();
  });
  it("blocks resume after close failure while permitting explicit close retry",
    async () => {
      const { runtime, context } = adapter();
      const result = outcome(runtime.resume());
      context.close.mockRejectedValueOnce(new Error("close fault"));
      await expect(runtime.close()).rejects.toThrow("close fault");
      await settle(); expect(result.failure).toHaveBeenCalledOnce();
      await expect(runtime.resume()).rejects.toThrow("context closed");
      await runtime.close(); expect(context.close).toHaveBeenCalledTimes(2);
    });
  it.each(["resolve", "reject"])("ignores late native %s after cancellation",
    async (kind) => {
      const { runtime, context } = adapter(); const result = outcome(runtime.resume());
      await runtime.close();
      if (kind === "resolve") context.task.resolve();
      else context.task.reject(new Error("late private"));
      await settle();
      expect(result.failure).toHaveBeenCalledOnce();
      expect(result.success).not.toHaveBeenCalled();
      expect(context.resume).toHaveBeenCalledOnce();
    });
  it.each(["resolve", "reject"])("isolates late timed-out %s from a new attempt",
    async (kind) => {
      const { runtime, context } = adapter(); const old = context.task;
      const expired = outcome(runtime.resume());
      await vi.advanceTimersByTimeAsync(5000);
      context.task = deferred<void>();
      const task = runtime.resume(); const next = outcome(task);
      if (kind === "resolve") old.resolve(); else old.reject(new Error("late"));
      await settle(); expect(next.success).not.toHaveBeenCalled();
      expect(runtime.resume()).toBe(task);
      context.currentTime = .01; await nativeDone(context);
      expect(expired.failure).toHaveBeenCalledOnce();
      expect(next.success).toHaveBeenCalledOnce();
      expect(context.resume).toHaveBeenCalledTimes(2);
    });
});

it("controller reports fixed failure, retains failed close, and explicitly retries",
  async () => {
    const audio = createStageAudio({ available: () => true,
      audioFactory: createBrowserAudio });
    const first = audio.enable(click); const old = contexts[0]!;
    old.close.mockRejectedValueOnce(new Error("private close fault"));
    await vi.advanceTimersByTimeAsync(5000); await first; await settle();
    expect(audio.getSnapshot()).toEqual({ mode: "muted", issue: AUDIO_FAILURE });
    expect(old.close).toHaveBeenCalledOnce();
    const retry = audio.enable(click); const next = contexts[1]!;
    expect(audio.getSnapshot().mode).toBe("muted");
    next.currentTime = .01; await nativeDone(next); await retry;
    expect(audio.getSnapshot()).toEqual({ mode: "enabled", issue: null });
    audio.dispose(); await settle();
    expect(old.close).toHaveBeenCalledTimes(2);
    expect(next.close).toHaveBeenCalledOnce();
    expect(audio.getSnapshot().mode).toBe("disposed");
  });
