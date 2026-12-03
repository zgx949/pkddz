/** R1 automation faults must remain local and preserve voice stop ownership. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { createStageAudio } from "../../../src/audio/controller";
import { createShowmatchAudio } from "../../../src/audio/bidding/showmatch-audio";
import { click } from "../test-support";
import { evaluateShowmatch } from "../../../src/timeline/showmatch-evaluate";
import { bidTimeline } from "../../timeline/showmatch-test-support";
import { MUSIC_FAILURE, type MusicRuntime } from "../../../src/audio/bgm/types";
import { MusicTransport } from "../../../src/audio/bgm/transport";
import { nativeHarness, flush, frame, type Automation } from "./failure-test-support";

afterEach(() => vi.unstubAllGlobals());
const automations: Automation[] = ["hold", "ramp"];
const phases = ["startup", "attack", "release"] as const;
const boundaries = ["pause", "seek", "mute", "dispose"] as const;

describe.each(automations)("native music %s fault", (automation) => {
  it.each(phases)("isolates %s including broken error observers", async (phase) => {
    const h = nativeHarness(); let now = 0;
    const audio = createStageAudio({ available: () => true, clock: () => now,
      origin: location.origin, audioFactory: () => h.runtime });
    const notify = vi.fn();
    h.runtime.music!.onFailure!(() => { throw new Error("Broken observer"); });
    h.runtime.music!.onFailure!(async () => { throw new Error("Async observer"); });
    const unsubscribe = h.runtime.music!.onFailure!(notify);
    if (phase === "startup") h.context.fault = automation;
    audio.update(frame(0)); await audio.enable(click); await flush();
    if (phase !== "startup") h.context.fault = automation;
    now = 200; audio.update(frame(now, { voice: true })); await flush();
    const voice = h.context.sources.find((source) => !source.loop)!;
    expect(voice.start).toHaveBeenCalledOnce();
    if (phase === "release") voice.finish();
    await flush();
    expect(audio.getSnapshot()).toEqual({ mode: "enabled", issue: null });
    expect(audio.music.getSnapshot().issue).toBe(MUSIC_FAILURE);
    expect(notify).toHaveBeenCalledOnce(); expect(h.context.failures).toBe(1);
    expect(voice.gain!.gain.value).toBeCloseTo(.576);
    expect(h.context.sources[0]!.stop).toHaveBeenCalledOnce();
    expect(h.context.sources[0]!.buffer).toBeNull();
    // A late voice ending cannot retry the failed bus or notify twice.
    voice.finish(); await flush(); expect(notify).toHaveBeenCalledOnce();
    unsubscribe(); h.context.fault = null;
    audio.music.setEnabled(false); audio.music.setEnabled(true); await flush();
    expect(audio.music.getSnapshot().issue).toBeNull();
    audio.dispose(); await flush();
    expect(h.context.sources.every((source) => source.buffer === null)).toBe(true);
    expect(h.context.close).toHaveBeenCalledOnce();
  });
});

describe.each(phases)("%s music failure voice lifecycle", (phase) => {
  it.each(boundaries)("retains every source for %s", async (boundary) => {
    const h = nativeHarness(); let now = 0;
    const audio = createStageAudio({ available: () => true, clock: () => now,
      origin: location.origin, audioFactory: () => h.runtime });
    if (phase === "startup") h.context.fault = "hold";
    audio.update(frame(0)); await audio.enable(click); await flush();
    if (phase !== "startup") h.context.fault = "hold";
    now = 200; audio.update(frame(now, { voice: true })); await flush();
    if (phase === "release") {
      h.context.sources.find((source) => !source.loop)!.finish(); await flush();
      now = 210; audio.update(frame(now, { voice: true, seek: 1 })); await flush();
    }
    const voice = h.context.sources.filter((source) => !source.loop).at(-1)!;
    expect(voice.stop).not.toHaveBeenCalled();
    if (boundary === "pause") audio.update(frame(now, { playing: false }));
    if (boundary === "seek") audio.update(frame(500, { playing: false, seek: 2 }));
    if (boundary === "mute") audio.mute();
    if (boundary === "dispose") audio.dispose();
    await flush();
    expect(voice.stop).toHaveBeenCalledOnce();
    expect(voice.disconnect).toHaveBeenCalledOnce(); expect(voice.buffer).toBeNull();
    expect(audio.getSnapshot().issue).toBeNull();
    audio.dispose(); await flush();
    expect(h.context.sources.every((source) => source.buffer === null)).toBe(true);
  });
});

it.each(boundaries)("keeps actual bid voice ownership through %s", async (boundary) => {
  const h = nativeHarness(); let now = 0;
  const audio = createShowmatchAudio({ available: () => true,
    audioFactory: () => h.runtime, clock: () => now });
  const timeline = bidTimeline();
  const view = (time: number, playing = true, seekId = 0) => ({
    state: evaluateShowmatch(timeline, time), playing, seekId, rate: 1,
  });
  audio.update(view(1000)); await audio.enable(click); await flush();
  audio.update(view(1000));
  h.context.fault = "ramp";
  now = 50; audio.update(view(1150)); await flush();
  const voice = h.context.sources.find((source) => !source.loop)!;
  expect(voice.start).toHaveBeenCalledOnce();
  expect(voice.gain!.gain.value).toBeCloseTo(.648);
  expect(audio.getSnapshot()).toEqual({ mode: "enabled", issue: null });
  expect(audio.music.getSnapshot().issue).toBe(MUSIC_FAILURE);
  if (boundary === "pause") audio.update(view(1150, false));
  if (boundary === "seek") audio.update(view(1150, false, 1));
  if (boundary === "mute") audio.mute();
  if (boundary === "dispose") audio.dispose();
  await flush(); expect(voice.stop).toHaveBeenCalledOnce();
  expect(voice.buffer).toBeNull(); expect(voice.disconnect).toHaveBeenCalledOnce();
  expect(audio.getSnapshot().issue).toBeNull(); audio.dispose(); await flush();
});

it("normal overlapping voices restore only after the last voice ends", async () => {
  const h = nativeHarness();
  const music = h.runtime.music!.loop(h.data, 0, 1);
  const notify = vi.fn(); h.runtime.music!.onFailure!(notify);
  const request = { offset: 0, duration: 1, rate: 1, volume: .8 };
  const first = h.runtime.voice(h.data, request);
  const second = h.runtime.voice(h.data, request);
  const gain = h.context.gains[0]!.gain;
  first.stop(); await flush();
  expect(gain.linearRampToValueAtTime).toHaveBeenLastCalledWith(.0084, 1.35);
  second.stop(); await flush();
  expect(gain.linearRampToValueAtTime.mock.lastCall![0]).toBeCloseTo(.042);
  expect(notify).not.toHaveBeenCalled(); music.stop(); await h.runtime.close();
});

it("unsubscribes faults and ignores callbacks from an old binding", async () => {
  const callbacks: (() => void)[] = [];
  const unsubscribes: ReturnType<typeof vi.fn>[] = [];
  const runtime: MusicRuntime = {
    load: async () => ({ duration: 3 }),
    loop: () => ({ ended: new Promise<void>(() => {}), stop: () => {} }),
    volume: () => {}, onFailure(listener) {
      callbacks.push(listener); const unsubscribe = vi.fn();
      unsubscribes.push(unsubscribe); return unsubscribe;
    },
  };
  const music = new MusicTransport(() => 0);
  music.update(frame(0).music!); music.attach(runtime); await flush();
  music.detach(); expect(unsubscribes[0]).toHaveBeenCalledOnce();
  music.attach(runtime); await flush();
  callbacks[0]!(); expect(music.getSnapshot().issue).toBeNull();
  callbacks[1]!(); expect(music.getSnapshot().issue).toBe(MUSIC_FAILURE);
  music.dispose(); expect(unsubscribes[1]).toHaveBeenCalledOnce();
  callbacks[0]!(); callbacks[1]!();
  music.attach(runtime); await flush();
  expect(music.getSnapshot().issue).toBeNull(); music.dispose();
});

it("late old speech releases only the new music bus and never the retired bus",
  async () => {
    const h = nativeHarness(); const notify = vi.fn();
    h.runtime.music!.onFailure!(notify);
    const oldMusic = h.runtime.music!.loop(h.data, 0, 1);
    const voice = h.runtime.voice(h.data,
      { offset: 0, duration: 1, rate: 1, volume: .8 });
    oldMusic.stop();
    const newMusic = h.runtime.music!.loop(h.data, 0, 1);
    h.context.gains[0]!.gain.cancelAndHoldAtTime.mockImplementation(() => {
      throw new Error("Retired music bus");
    });
    voice.stop(); await flush();
    expect(notify).not.toHaveBeenCalled();
    expect(h.context.sources[2]!.stop).not.toHaveBeenCalled();
    expect(h.context.gains[2]!.gain.linearRampToValueAtTime.mock.lastCall![0])
      .toBeCloseTo(.042);
    newMusic.stop(); await h.runtime.close();
  });
