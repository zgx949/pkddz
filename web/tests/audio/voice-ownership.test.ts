/** Even an independently broken music observer cannot orphan a started voice. */
import { afterEach, expect, it, vi } from "vitest";
import { createStageAudio } from "../../src/audio/controller";
import { click } from "./test-support";
import { MUSIC_FAILURE } from "../../src/audio/bgm/types";
import { nativeHarness, flush, frame } from "./bgm/failure-test-support";

const fault = vi.hoisted(() => ({ after: false }));
vi.mock("../../src/audio/bgm/native", async (importOriginal) => {
  const module = await importOriginal<typeof import("../../src/audio/bgm/native")>();
  return { ...module, createNativeMusic(context: AudioContext) {
    const native = module.createNativeMusic(context);
    return { ...native, speech(handle: Parameters<typeof native.speech>[0]) {
      if (fault.after) native.speech(handle);
      throw new Error("Independent observer fault");
    } };
  } };
});
afterEach(() => vi.unstubAllGlobals());

it.each([false, true])("keeps ownership for after=%s", async (after) => {
  fault.after = after;
  const h = nativeHarness(); const notice = vi.fn();
  h.runtime.music!.onFailure!(notice);
  const handle = h.runtime.voice(h.data,
    { offset: 0, duration: 1, rate: 1, volume: .8 });
  expect(notice).toHaveBeenCalledOnce();
  expect(h.context.sources[0]!.start).toHaveBeenCalledOnce();
  await h.runtime.close(); await handle.ended; await flush();
  expect(h.context.sources[0]!.stop).toHaveBeenCalledOnce();
  expect(h.context.sources[0]!.disconnect).toHaveBeenCalledOnce();
  expect(h.context.sources[0]!.buffer).toBeNull();
});

it.each(["pause", "seek", "mute", "dispose"])(
  "returns voice ownership to the controller for %s", async (boundary) => {
    fault.after = false;
    const h = nativeHarness(); let now = 0;
    const audio = createStageAudio({ available: () => true, clock: () => now,
      audioFactory: () => h.runtime, origin: location.origin });
    audio.update(frame(0)); await audio.enable(click); await flush();
    now = 200; audio.update(frame(now, { voice: true })); await flush();
    const voice = h.context.sources.find((source) => !source.loop)!;
    expect(audio.getSnapshot()).toEqual({ mode: "enabled", issue: null });
    expect(audio.music.getSnapshot().issue).toBe(MUSIC_FAILURE);
    expect(voice.stop).not.toHaveBeenCalled();
    if (boundary === "pause") audio.update(frame(now, { playing: false }));
    if (boundary === "seek") audio.update(frame(now, { playing: false, seek: 1 }));
    if (boundary === "mute") audio.mute();
    if (boundary === "dispose") audio.dispose();
    await flush(); expect(voice.stop).toHaveBeenCalledOnce();
    expect(voice.disconnect).toHaveBeenCalledOnce(); expect(voice.buffer).toBeNull();
    expect(audio.getSnapshot().issue).toBeNull(); audio.dispose(); await flush();
  });
