/** Both modes use opening music until the actual play segment begins. */
import { expect, it, vi } from "vitest";
import { createShowmatchAudio } from "../../../src/audio/bidding/showmatch-audio";
import { click, harness, makeFrame, settle } from "../test-support";
import { musicFrame } from "../../../src/audio/bgm/frames";
import { fullTimeline } from "../../timeline/showmatch-test-support";
import { evaluateShowmatch } from "../../../src/timeline/showmatch-evaluate";

it("maps an empty lobby, dealt opening and active play without mutating state", () => {
  expect(musicFrame(makeFrame(0, { state: null, playing: false,
    identity: { gameId: "", revision: 0 } }))).toMatchObject({
    track: "lobby", playing: true,
  });
  const play = makeFrame(500); const source = play.state!;
  expect(musicFrame(play)).toMatchObject({ track: "game", timeMs: 500 });
  const opening = { ...play, state: { ...source,
    overlay: { ...source.overlay, status: "DEALT" as const } } };
  expect(musicFrame(opening).track).toBe("lobby");
  expect(source.overlay.status).toBe("PLAYING");
});
it("switches bid to play on one owner and follows global seek and rate", async () => {
  const h = harness(); const load = vi.fn(async () => ({ duration: 10 }));
  const loop = vi.fn(() => ({ ended: new Promise<void>(() => {}), stop: vi.fn() }));
  Object.assign(h.runtime, { music: { load, loop, volume: vi.fn() } });
  const audio = createShowmatchAudio({ available: () => true,
    audioFactory: h.audioFactory, clock: () => 0 });
  const timeline = fullTimeline();
  audio.update({ state: evaluateShowmatch(timeline, 0), playing: true,
    rate: 1, seekId: 0 });
  await audio.enable(click); await settle();
  expect(load).toHaveBeenLastCalledWith("lobby", expect.any(AbortSignal));
  const first = loop.mock.results[0]!.value;
  const play = timeline.segments[1]!;
  if (play.kind !== "play") throw new Error("Missing fixture play segment");
  audio.update({ state: evaluateShowmatch(timeline, play.start_ms + 3000),
    playing: true, rate: 2, seekId: 1 }); await settle();
  expect(first.stop).toHaveBeenCalledOnce();
  expect(load).toHaveBeenLastCalledWith("game", expect.any(AbortSignal));
  expect(loop).toHaveBeenLastCalledWith({ duration: 10 }, 3, 2);
  expect(h.audioFactory).toHaveBeenCalledOnce(); audio.dispose(); h.audio.dispose();
});
