/** Explicit transport time controls real source offset, duration, rate and lifetime. */
import { describe, expect, it, vi } from "vitest";
import { createStageAudio } from "../../src/audio/controller";
import { click, harness, makeFrame, settle, voiceClip } from "./test-support";

describe("voice transport", () => {
  it("constructs and refreshes silently; synthetic click cannot unlock", async () => {
    const h = harness(); h.audio.update(makeFrame(200));
    await h.audio.enable({ type: "click", isTrusted: false });
    await h.audio.enable({ type: "mousemove", isTrusted: true });
    expect(h.audioFactory).not.toHaveBeenCalled();
    expect(h.runtime.load).not.toHaveBeenCalled();
    h.audio.dispose();
  });

  it("defaults jsdom to silent with no context or IO", async () => {
    const factory = vi.fn(); const fetcher = vi.spyOn(globalThis, "fetch");
    const audio = createStageAudio({ audioFactory: factory });
    audio.update(makeFrame(200)); await audio.enable(click);
    expect(audio.getSnapshot().mode).toBe("unavailable");
    expect(factory).not.toHaveBeenCalled(); expect(fetcher).not.toHaveBeenCalled();
    audio.dispose();
  });

  it("plays current offset once across cloned same-seq refreshes", async () => {
    const h = harness(); h.audio.update(makeFrame(350));
    await h.audio.enable(click); await settle();
    expect(h.runtime.voice).toHaveBeenCalledWith({ duration: 3 }, {
      offset: 0.25, duration: 1.75, rate: 1, volume: 0.8,
    });
    h.audio.update(makeFrame(350)); h.audio.update(makeFrame(350));
    h.advance(100); h.audio.update(makeFrame(450)); await settle();
    expect(h.runtime.load).toHaveBeenCalledTimes(1);
    expect(h.runtime.voice).toHaveBeenCalledTimes(1); h.audio.dispose();
  });

  it("pause stops immediately; resume uses timeline offset", async () => {
    const h = harness(); h.audio.update(makeFrame(200));
    await h.audio.enable(click); await settle();
    h.audio.update(makeFrame(400, { playing: false }));
    expect(h.handles[0]!.stop).toHaveBeenCalledTimes(1);
    h.audio.update(makeFrame(400, { playing: false }));
    expect(h.runtime.load).toHaveBeenCalledTimes(1);
    h.audio.update(makeFrame(400)); await settle();
    expect(h.runtime.voice).toHaveBeenLastCalledWith({ duration: 3 },
      expect.objectContaining({ offset: 0.3, duration: 1.7 })); h.audio.dispose();
  });

  it.each([0.25, 0.5, 2, 8])("applies rate %s at explicit offset", async (rate) => {
    const h = harness(); h.audio.update(makeFrame(200));
    await h.audio.enable(click); await settle();
    h.audio.update(makeFrame(500, { rate })); await settle();
    expect(h.handles[0]!.stop).toHaveBeenCalledTimes(1);
    expect(h.runtime.voice).toHaveBeenLastCalledWith({ duration: 3 }, {
      offset: 0.4, duration: 1.6, rate, volume: 0.8,
    }); h.audio.dispose();
  });

  it("backward, same-time seek and replay stop the prior generation", async () => {
    const h = harness(); h.audio.update(makeFrame(900));
    await h.audio.enable(click); await settle();
    h.audio.update(makeFrame(300)); await settle();
    h.audio.update(makeFrame(300, { seekId: 1 })); await settle();
    h.audio.update(makeFrame(0, { seekId: 2 })); await settle();
    expect(h.handles).toHaveLength(3);
    expect(h.handles.every((handle) => vi.mocked(handle.stop).mock.calls.length === 1))
      .toBe(true);
    h.advance(150); h.audio.update(makeFrame(150, { seekId: 2 })); await settle();
    expect(h.runtime.voice).toHaveBeenLastCalledWith({ duration: 3 },
      expect.objectContaining({ offset: 0 })); h.audio.dispose();
  });

  it("new timeline revisions and game identities stop old sources", async () => {
    const h = harness(); h.audio.update(makeFrame(200));
    await h.audio.enable(click); await settle();
    h.audio.update(makeFrame(200, {
      identity: { gameId: "audio-fixture", revision: 2 },
    }));
    await settle();
    h.audio.update(makeFrame(200, { identity: { gameId: "another", revision: 1 } }));
    await settle();
    expect(h.runtime.voice).toHaveBeenCalledTimes(3);
    expect(h.handles[0]!.stop).toHaveBeenCalledTimes(1);
    expect(h.handles[1]!.stop).toHaveBeenCalledTimes(1); h.audio.dispose();
  });

  it("clears audio on null state and at the right-open clip endpoint", async () => {
    const h = harness(); h.audio.update(makeFrame(200));
    await h.audio.enable(click); await settle();
    h.audio.update(makeFrame(2100));
    expect(h.handles[0]!.stop).toHaveBeenCalledTimes(1);
    h.audio.update(makeFrame(200)); await settle();
    h.audio.update(makeFrame(200, { state: null }));
    expect(h.handles[1]!.stop).toHaveBeenCalledTimes(1); h.audio.dispose();
  });

  it("bounds volume and never fetches a rejected secret URL", async () => {
    const h = harness({ voiceVolume: 9 });
    h.audio.update(makeFrame(200)); await h.audio.enable(click); await settle();
    expect(h.runtime.voice).toHaveBeenLastCalledWith({ duration: 3 },
      expect.objectContaining({ volume: 1 }));
    h.audio.update(makeFrame(200, {}, [voiceClip({ payload: {
      src: "https://secret.test/private?token=private", envelope: "unused",
    } })])); await settle();
    expect(h.runtime.load).toHaveBeenCalledTimes(1);
    expect(h.audio.getSnapshot().issue).toBe("本地声音暂不可用，可静音后重试。");
    expect(JSON.stringify(h.audio.getSnapshot())).not.toContain("private");
    h.audio.dispose();
  });
});
