/** Late decoding and unlock promises cannot escape their owner generation. */
import { describe, expect, it, vi } from "vitest";
import {
  click, deferred, harness, makeFrame, settle, type DecodedAudio,
} from "./test-support";

describe("async audio ownership", () => {
  it("accounts for decode latency at the explicit playback rate", async () => {
    const h = harness(); const load = deferred<DecodedAudio>();
    vi.mocked(h.runtime.load).mockReturnValue(load.promise);
    h.audio.update(makeFrame(200, { rate: 2 })); await h.audio.enable(click);
    h.advance(175); load.resolve({ duration: 3 }); await settle();
    expect(h.runtime.voice).toHaveBeenCalledWith({ duration: 3 }, {
      offset: 0.45, duration: 1.55, rate: 2, volume: 0.8,
    }); h.audio.dispose();
  });

  it.each(["pause", "seek", "revision", "mute", "dispose", "empty"])(
    "aborts load and discards late success after %s", async (action) => {
      const h = harness(); const load = deferred<DecodedAudio>();
      vi.mocked(h.runtime.load).mockReturnValue(load.promise);
      h.audio.update(makeFrame(200)); await h.audio.enable(click);
      const signal = vi.mocked(h.runtime.load).mock.calls[0]![1];
      if (action === "pause") h.audio.update(makeFrame(200, { playing: false }));
      if (action === "seek") h.audio.update(makeFrame(0, { seekId: 1 }));
      if (action === "revision") h.audio.update(makeFrame(0, {
        identity: { gameId: "audio-fixture", revision: 2 },
      }));
      if (action === "mute") h.audio.mute();
      if (action === "dispose") h.audio.dispose();
      if (action === "empty") h.audio.update(makeFrame(200, { state: null }));
      expect(signal.aborted).toBe(true);
      load.resolve({ duration: 3 }); await settle();
      expect(h.runtime.voice).not.toHaveBeenCalled(); h.audio.dispose();
    },
  );

  it("does not start an already expired clip after late decoding", async () => {
    const h = harness(); const load = deferred<DecodedAudio>();
    vi.mocked(h.runtime.load).mockReturnValue(load.promise);
    h.audio.update(makeFrame(200)); await h.audio.enable(click);
    h.advance(2100); load.resolve({ duration: 3 }); await settle();
    expect(h.runtime.voice).not.toHaveBeenCalled(); h.audio.dispose();
  });

  it("old same-id decode cannot replace the current seek generation", async () => {
    const h = harness(); const first = deferred<DecodedAudio>();
    const second = deferred<DecodedAudio>();
    vi.mocked(h.runtime.load).mockReturnValueOnce(first.promise)
      .mockReturnValueOnce(second.promise);
    h.audio.update(makeFrame(200)); await h.audio.enable(click);
    h.audio.update(makeFrame(600, { seekId: 1 }));
    second.resolve({ duration: 3 }); await settle();
    first.resolve({ duration: 3 }); await settle();
    expect(h.runtime.voice).toHaveBeenCalledTimes(1);
    expect(h.runtime.voice).toHaveBeenCalledWith({ duration: 3 },
      expect.objectContaining({ offset: 0.5 })); h.audio.dispose();
  });

  it("failure is fixed and sticky, with no per-refresh retry storm", async () => {
    const h = harness(); vi.mocked(h.runtime.load).mockRejectedValue(
      new Error("http://secret.invalid/?token=private"));
    h.audio.update(makeFrame(200)); await h.audio.enable(click); await settle();
    h.audio.update(makeFrame(200)); await settle();
    expect(h.runtime.load).toHaveBeenCalledTimes(1);
    expect(h.audio.getSnapshot().issue).not.toContain("secret");
    h.audio.mute(); expect(h.audio.getSnapshot().issue).toBeTruthy();
    vi.mocked(h.runtime.load).mockResolvedValue({ duration: 3 });
    await h.audio.enable(click); expect(h.audio.getSnapshot().issue).toBeNull();
    h.audio.dispose();
  });

  it("disposes once and stops all owned nodes", async () => {
    const h = harness(); h.audio.update(makeFrame(200));
    await h.audio.enable(click); await settle();
    const notify = vi.fn(); const unsubscribe = h.audio.subscribe(notify);
    h.audio.dispose(); h.audio.dispose(); unsubscribe();
    await h.audio.enable(click); h.audio.update(makeFrame(300));
    expect(h.runtime.close).toHaveBeenCalledTimes(1);
    expect(h.handles[0]!.stop).toHaveBeenCalledTimes(1);
    expect(h.audio.getSnapshot().mode).toBe("disposed");
    expect(notify).toHaveBeenCalledTimes(1);
  });

  it("cancels an in-flight unlock and requires another genuine click", async () => {
    const h = harness(); const resume = deferred<void>();
    vi.mocked(h.runtime.resume).mockReturnValue(resume.promise);
    h.audio.update(makeFrame(200)); const enabling = h.audio.enable(click);
    h.audio.mute(); resume.resolve(); await enabling; await settle();
    expect(h.audio.getSnapshot().mode).toBe("muted");
    expect(h.runtime.voice).not.toHaveBeenCalled();
    expect(h.runtime.close).toHaveBeenCalledTimes(1); h.audio.dispose();
  });

  it("interruption stays silent until another explicit unlock", async () => {
    const h = harness(); h.audio.update(makeFrame(200));
    await h.audio.enable(click); await settle();
    Object.defineProperty(h.runtime, "state", {
      value: "suspended", configurable: true,
    });
    h.audio.update(makeFrame(250));
    expect(h.audio.getSnapshot().mode).toBe("muted");
    h.audio.update(makeFrame(300)); expect(h.runtime.resume).toHaveBeenCalledTimes(1);
    Object.defineProperty(h.runtime, "state", { value: "running", configurable: true });
    await h.audio.enable(click); await settle();
    expect(h.runtime.resume).toHaveBeenCalledTimes(2); h.audio.dispose();
  });

  it("a failed resume stays muted and closes its context", async () => {
    const h = harness();
    vi.mocked(h.runtime.resume).mockRejectedValue(new Error("private detail"));
    await h.audio.enable(click);
    expect(h.audio.getSnapshot()).toEqual({ mode: "muted",
      issue: "本地声音暂不可用，可静音后重试。" });
    expect(h.runtime.close).toHaveBeenCalledTimes(1);
    expect(h.runtime.load).not.toHaveBeenCalled(); h.audio.dispose();
  });

  it("late old close failure cannot taint a newer successful unlock", async () => {
    const h = harness(); const closing = deferred<void>();
    vi.mocked(h.runtime.close).mockReturnValueOnce(closing.promise);
    await h.audio.enable(click); h.audio.mute(); await h.audio.enable(click);
    closing.reject(new Error("old private error")); await settle();
    expect(h.audio.getSnapshot()).toEqual({ mode: "enabled", issue: null });
    h.audio.dispose();
  });

  it("an aborted rejection cannot notify a newer timeline", async () => {
    const h = harness(); const loading = deferred<DecodedAudio>();
    vi.mocked(h.runtime.load).mockReturnValueOnce(loading.promise);
    h.audio.update(makeFrame(200)); await h.audio.enable(click);
    h.audio.update(makeFrame(0, { identity: { gameId: "next", revision: 2 } }));
    loading.reject(new Error("old failure")); await settle();
    expect(h.audio.getSnapshot().issue).toBeNull(); h.audio.dispose();
  });
});
