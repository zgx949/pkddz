import { expect, it, vi } from "vitest";
import { DecodedCache } from "../../src/audio/transport/decoded-cache";
import { upcomingAudio } from "../../src/audio/transport/prefetch";
import type { AudioClip } from "../../src/timeline/state";
import { click, deferred, harness, makeFrame, settle, voiceClip } from "./test-support";

it("deduplicates in-flight src loads and evicts least recently used buffers", async () => {
  const h = harness();
  const cache = new DecodedCache(h.runtime, 2);
  const first = cache.load("a"); const same = cache.load("a");
  expect(first).toBe(same); await first;
  await cache.load("b"); await cache.load("a"); await cache.load("c");
  expect(h.runtime.load).toHaveBeenCalledTimes(3);
  await cache.load("b"); expect(h.runtime.load).toHaveBeenCalledTimes(4);
});

it("prefetches on unlock and starts a short callout at zero without another fetch", async () => {
  const h = harness();
  const clip = voiceClip({ start_ms: 200, duration_ms: 120 }) as AudioClip;
  h.audio.update(makeFrame(0, { prefetch: [clip] }, [clip]));
  expect(h.runtime.load).not.toHaveBeenCalled();
  await h.audio.enable(click); await settle();
  expect(h.runtime.load).toHaveBeenCalledOnce();
  h.advance(216); h.audio.update(makeFrame(216, { prefetch: [clip] }, [clip]));
  await settle();
  expect(h.runtime.load).toHaveBeenCalledOnce();
  expect(h.runtime.voice).toHaveBeenCalledWith({ duration: 3 },
    expect.objectContaining({ offset: 0, duration: .12 }));
  h.audio.dispose();
});

it("isolates a failed clip and still voices the next src without unlocking again", async () => {
  const h = harness();
  vi.mocked(h.runtime.load).mockRejectedValueOnce(new Error("private URL"));
  h.audio.update(makeFrame(200)); await h.audio.enable(click); await settle();
  expect(h.audio.getSnapshot().mode).toBe("enabled");
  const clip = voiceClip({ id: "next", payload: {
    src: "/media/audio/next.wav", envelope: "unused",
  } });
  h.audio.update(makeFrame(300, {}, [clip])); await settle();
  expect(h.runtime.voice).toHaveBeenCalledOnce();
  expect(JSON.stringify(h.audio.getSnapshot())).not.toContain("private");
  h.audio.dispose();
});

it("drops late prefetch after mute or seek and never starts a ghost source", async () => {
  const h = harness(); const pending = deferred<{ duration: number }>();
  vi.mocked(h.runtime.load).mockReturnValue(pending.promise);
  const clip = voiceClip() as AudioClip;
  h.audio.update(makeFrame(0, { prefetch: [clip] }));
  await h.audio.enable(click);
  h.audio.update(makeFrame(0, { seekId: 1, playing: false }));
  h.audio.mute(); pending.resolve({ duration: 1 }); await settle();
  expect(h.runtime.voice).not.toHaveBeenCalled();
  expect(vi.mocked(h.runtime.load).mock.calls[0]![1].aborted).toBe(true);
  h.audio.dispose();
});

it("limits lookahead to the current and imminent audio clips", () => {
  const current = voiceClip({ start_ms: 100 });
  const next = voiceClip({ id: "next", start_ms: 5000 });
  const distant = voiceClip({ id: "distant", start_ms: 20000 });
  expect(upcomingAudio([current, next, distant], 200)).toEqual([current, next]);
});

it("can finish prefetching while the unlocked presentation is paused", async () => {
  const h = harness(); const pending = deferred<{ duration: number }>();
  vi.mocked(h.runtime.load).mockReturnValue(pending.promise);
  const clip = voiceClip() as AudioClip;
  const paused = makeFrame(0, { prefetch: [clip], playing: false });
  h.audio.update(paused); await h.audio.enable(click);
  h.audio.update(paused);
  expect(vi.mocked(h.runtime.load).mock.calls[0]![1].aborted).toBe(false);
  pending.resolve({ duration: 3 }); await settle();
  expect(h.runtime.voice).not.toHaveBeenCalled(); h.audio.dispose();
});

it("preserves the first 50ms offset when unlocking inside a prefetched clip", async () => {
  const h = harness();
  const clip = voiceClip({ start_ms: 200, duration_ms: 800 }) as AudioClip;
  h.audio.update(makeFrame(250, { prefetch: [clip] }, [clip]));
  await h.audio.enable(click); await settle();
  expect(h.runtime.voice).toHaveBeenCalledWith({ duration: 3 },
    expect.objectContaining({ offset: .05, duration: .75 }));
  h.audio.dispose();
});

it("preserves the first 50ms offset after an explicit seek", async () => {
  const h = harness();
  const clip = voiceClip({ start_ms: 200, duration_ms: 800 }) as AudioClip;
  h.audio.update(makeFrame(0, { prefetch: [clip] }, [clip]));
  await h.audio.enable(click); await settle();
  h.advance(250);
  h.audio.update(makeFrame(250, { prefetch: [clip], seekId: 1 }, [clip]));
  await settle();
  expect(h.runtime.voice).toHaveBeenCalledWith({ duration: 3 },
    expect.objectContaining({ offset: .05, duration: .75 }));
  h.audio.dispose();
});
