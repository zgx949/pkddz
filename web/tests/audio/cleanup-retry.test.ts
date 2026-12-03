/** P2-1: failed retired resources retain ownership across sessions and disposal. */
import { describe, expect, it, vi } from "vitest";
import { click, deferred, harness, makeFrame, settle } from "./test-support";

describe("retired runtime cleanup", () => {
  it("retries the failed old context while disposing the newer context", async () => {
    const first = harness(); const second = harness();
    vi.mocked(first.audioFactory).mockReturnValueOnce(first.runtime)
      .mockReturnValueOnce(second.runtime);
    vi.mocked(first.runtime.close).mockRejectedValueOnce(new Error("private"))
      .mockResolvedValue(undefined);
    first.audio.update(makeFrame(200)); await first.audio.enable(click);
    first.audio.mute(); await settle();
    expect(first.audio.getSnapshot().issue).toBeTruthy();
    await first.audio.enable(click); await settle();
    expect(first.audio.getSnapshot().issue).toBeNull();
    expect(second.runtime.close).not.toHaveBeenCalled();
    first.audio.dispose(); await settle();
    expect(first.runtime.close).toHaveBeenCalledTimes(2);
    expect(second.runtime.close).toHaveBeenCalledTimes(1);
    first.audio.dispose(); expect(first.runtime.close).toHaveBeenCalledTimes(2);
    second.audio.dispose();
  });

  it("deduplicates close and retries failure after disposal", async () => {
    const h = harness(); const task = deferred<void>();
    vi.mocked(h.runtime.close).mockReturnValueOnce(task.promise)
      .mockResolvedValue(undefined);
    await h.audio.enable(click); h.audio.mute(); h.audio.dispose(); h.audio.mute();
    expect(h.runtime.close).toHaveBeenCalledTimes(1);
    task.reject(new Error("transient")); await settle();
    expect(h.audio.getSnapshot().mode).toBe("disposed");
    expect(h.runtime.close).toHaveBeenCalledTimes(1);
    h.audio.dispose(); await settle();
    expect(h.runtime.close).toHaveBeenCalledTimes(2);
    h.audio.mute(); expect(h.runtime.close).toHaveBeenCalledTimes(2);
  });

  it("retains synchronous close failure without automatic retry loops", async () => {
    const h = harness(); vi.mocked(h.runtime.close).mockImplementation(() => {
      throw new Error("private close fault");
    });
    await h.audio.enable(click); h.audio.dispose(); await settle(); await settle();
    expect(h.runtime.close).toHaveBeenCalledTimes(1);
    h.audio.dispose(); await settle(); expect(h.runtime.close).toHaveBeenCalledTimes(2);
    vi.mocked(h.runtime.close).mockResolvedValue(undefined);
    h.audio.mute(); await settle(); h.audio.dispose();
    expect(h.runtime.close).toHaveBeenCalledTimes(3);
  });

  it("isolates old errors from new and unrelated sessions", async () => {
    const first = harness(); const second = harness(); const unrelated = harness();
    const closing = deferred<void>();
    vi.mocked(first.audioFactory).mockReturnValueOnce(first.runtime)
      .mockReturnValueOnce(second.runtime);
    vi.mocked(first.runtime.close).mockReturnValueOnce(closing.promise)
      .mockResolvedValue(undefined);
    await first.audio.enable(click); first.audio.mute();
    await first.audio.enable(click); await unrelated.audio.enable(click);
    closing.reject(new Error("old private URL")); await settle();
    expect(first.audio.getSnapshot()).toEqual({ mode: "enabled", issue: null });
    expect(second.runtime.close).not.toHaveBeenCalled();
    first.audio.dispose(); await settle();
    expect(first.runtime.close).toHaveBeenCalledTimes(2);
    expect(second.runtime.close).toHaveBeenCalledTimes(1);
    expect(unrelated.runtime.close).not.toHaveBeenCalled();
    expect(unrelated.audio.getSnapshot().mode).toBe("enabled");
    unrelated.audio.dispose(); second.audio.dispose();
  });

  it("old decode completion stays cancelled after close fails and a new session opens",
    async () => {
      const first = harness(); const second = harness();
      const decode = deferred<{ duration: number }>();
      vi.mocked(first.audioFactory).mockReturnValueOnce(first.runtime)
        .mockReturnValueOnce(second.runtime);
      vi.mocked(first.runtime.load).mockReturnValue(decode.promise);
      vi.mocked(first.runtime.close).mockRejectedValueOnce(new Error("close"))
        .mockResolvedValue(undefined);
      first.audio.update(makeFrame(200)); await first.audio.enable(click);
      const signal = vi.mocked(first.runtime.load).mock.calls[0]![1];
      first.audio.mute(); await settle(); await first.audio.enable(click);
      decode.resolve({ duration: 3 }); await settle();
      expect(signal.aborted).toBe(true);
      expect(first.runtime.voice).not.toHaveBeenCalled();
      expect(second.runtime.voice).toHaveBeenCalledTimes(1);
      expect(first.audio.getSnapshot().issue).toBeNull();
      first.audio.dispose(); await settle(); second.audio.dispose();
    },
  );
});
