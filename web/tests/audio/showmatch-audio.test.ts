import { expect, it, vi } from "vitest";
import { evaluateShowmatch } from "../../src/timeline/showmatch-evaluate";
import { bidTimeline, fullTimeline, initialTimeline }
  from "../timeline/showmatch-test-support";
import type { ShowmatchTimeline } from "../../src/shared/types";
import { showmatchAudioFrame } from "../../src/showmatch/view/use-showmatch-audio";
import type { ShowmatchPlaybackState } from "../../src/showmatch/view/playback";
import { createShowmatchAudio } from "../../src/audio/bidding/showmatch-audio";
import { click, harness, settle } from "./test-support";
function homepageFrame(timeline: ShowmatchTimeline, time: number,
  patch: Partial<ShowmatchPlaybackState> = {}, audible = true) {
  return showmatchAudioFrame({ timeline, state: evaluateShowmatch(timeline, time),
    mode: "live", playing: true, rate: 1, time, camera: null,
    seekCommandId: 0, presentationRate: 1, ...patch }, audible);
}
it("creates one context owner on a trusted click across bid and play", async () => {
  const h = harness();
  const factory = vi.fn(() => h.runtime);
  const audio = createShowmatchAudio({ available: () => true,
    audioFactory: factory, clock: () => 0 });
  const timeline = fullTimeline();
  const update = (time: number) => audio.update({
    state: evaluateShowmatch(timeline, time),
    playing: true, rate: 1, seekId: 0 });
  update(1000); expect(factory).not.toHaveBeenCalled();
  await audio.enable({ type: "click", isTrusted: false });
  expect(factory).not.toHaveBeenCalled();
  await audio.enable(click); update(1000); await settle();
  update(1150); await settle(); expect(h.runtime.voice).toHaveBeenCalledOnce();
  update(5200); update(6500); await settle();
  expect(factory).toHaveBeenCalledOnce();
  audio.mute(); audio.dispose();
  expect(h.runtime.close).toHaveBeenCalled();
});
it("rejects forged trusted objects without an injected test runtime", async () => {
  const context = vi.fn(); vi.stubGlobal("AudioContext", context);
  const audio = createShowmatchAudio({ available: () => true });
  await audio.enable(click);
  expect(context).not.toHaveBeenCalled();
  audio.dispose(); vi.unstubAllGlobals();
});
it("cleans failed resumes and never enables after disposal", async () => {
  const h = harness();
  vi.mocked(h.runtime.resume).mockRejectedValue(new Error("blocked"));
  const audio = createShowmatchAudio({ available: () => true,
    audioFactory: () => h.runtime });
  await audio.enable(click);
  expect(audio.getSnapshot().mode).toBe("muted");
  expect(h.runtime.close).toHaveBeenCalled();
  audio.dispose(); await audio.enable(click);
  expect(audio.getSnapshot().mode).toBe("disposed");
});
it("plays an appended canonical effect at an observed endpoint once", async () => {
  const h = harness();
  const audio = createShowmatchAudio({ available: () => true,
    audioFactory: () => h.runtime, clock: () => 0 });
  const before = fullTimeline();
  const after = structuredClone(before);
  const play = after.segments[1];
  if (play?.kind !== "play") throw new Error("Missing play");
  play.timeline.clips.push({ id: "new-bomb", event_seq: 90, track: "fx",
    start_ms: 2000, duration_ms: 500, payload: { fx: "bomb" } });
  const frame = (timeline: typeof before) => ({
    state: evaluateShowmatch(timeline, play.start_ms + 2000),
    playing: true, rate: 1, seekId: 0,
  });
  audio.update(frame(before)); await audio.enable(click);
  audio.update(frame(after)); audio.update(frame(after));
  expect(h.runtime.cue).toHaveBeenCalledOnce();
  expect(h.runtime.cue).toHaveBeenCalledWith("bomb", .5, 1);
  audio.dispose();
});
it("reports a failed local bid preload while keeping later voices enabled", async () => {
  const h = harness();
  vi.mocked(h.runtime.load).mockRejectedValue(new Error("local unavailable"));
  const audio = createShowmatchAudio({ available: () => true,
    audioFactory: () => h.runtime });
  await audio.enable(click); await settle();
  audio.update({ state: null, playing: false, rate: 1, seekId: 0 });
  expect(audio.getSnapshot().mode).toBe("enabled");
  expect(audio.getSnapshot().issue).toContain("本地声音暂不可用");
  audio.dispose();
});
it("voices one endpoint append through the real homepage frame and owner", async () => {
  const h = harness();
  const audio = createShowmatchAudio({ available: () => true,
    audioFactory: () => h.runtime, clock: () => 0 });
  const initial = initialTimeline();
  const end = initial.duration_ms;
  const waiting = homepageFrame(initial, end);
  expect(waiting.playing).toBe(true);
  audio.update(waiting); await audio.enable(click); await settle();
  audio.update(waiting); audio.update(waiting);
  expect(h.runtime.voice).not.toHaveBeenCalled();
  audio.update(homepageFrame(bidTimeline(), end)); await settle();
  audio.update(homepageFrame(bidTimeline(), end));
  audio.update(homepageFrame(bidTimeline(), end + 50)); await settle();
  expect(h.runtime.voice).toHaveBeenCalledOnce();
  expect(h.runtime.voice).toHaveBeenCalledWith(expect.objectContaining({ duration: 3 }),
    expect.objectContaining({ offset: 0, duration: 3, rate: 1 }));
  audio.dispose();
});
it.each(["pause", "seek", "game", "mute", "inaudible", "replay"])(
  "keeps %s boundaries quiet through the homepage path", async (boundary) => {
    const h = harness();
    const audio = createShowmatchAudio({ available: () => true,
      audioFactory: () => h.runtime, clock: () => 0 });
    const initial = initialTimeline();
    const end = initial.duration_ms;
    const timeline = bidTimeline();
    const patch: Partial<ShowmatchPlaybackState> = {};
    if (boundary === "replay") patch.mode = "replay";
    audio.update(homepageFrame(initial, end, patch));
    await audio.enable(click); await settle();
    if (boundary === "pause") patch.playing = false;
    if (boundary === "seek") patch.seekCommandId = 1;
    if (boundary === "game") timeline.game_id = "different-game";
    if (boundary === "mute") audio.mute();
    audio.update(homepageFrame(timeline, end, patch, boundary !== "inaudible"));
    if (boundary === "mute") { await audio.enable(click); await settle(); }
    patch.playing = true;
    audio.update(homepageFrame(timeline, end + 50, patch)); await settle();
    audio.update(homepageFrame(timeline, end + 60, patch)); await settle();
    expect(h.runtime.voice).not.toHaveBeenCalled();
    audio.dispose();
  });
