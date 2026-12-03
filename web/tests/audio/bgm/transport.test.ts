/** Music transport probes cover independent failure and late scene generations. */
import { describe, expect, it, vi } from "vitest";
import { click, deferred, fakeHandle, harness, makeFrame, settle }
  from "../test-support";
import { MusicTransport } from "../../../src/audio/bgm/transport";
import { MUSIC_FAILURE, type MusicFrame, type MusicRuntime } from "../../../src/audio/bgm/types";

const frame: MusicFrame = { track: "lobby", timeMs: 1200, playing: true,
  rate: 1, gameId: "local", seekId: 0 };
function fixture() {
  let now = 0;
  const music = new MusicTransport(() => now);
  const handles: ReturnType<typeof fakeHandle>[] = [];
  const runtime: MusicRuntime = {
    load: vi.fn(async () => ({ duration: 10 })), volume: vi.fn(),
    loop: vi.fn(() => { const handle = fakeHandle(); handles.push(handle);
      return handle; }),
  };
  music.update(frame);
  return { music, runtime, handles, tick: (ms: number) => { now += ms; } };
}
describe("music follows picture transport", () => {
  it("is silent without an attached unlocked runtime and defaults low", () => {
    const h = fixture(); h.music.update(frame);
    expect(h.runtime.load).not.toHaveBeenCalled();
    expect(h.music.getSnapshot()).toEqual({ enabled: true, volume: .12, issue: null });
  });
  it("keeps one loop across ticks, stops before switching scene and game", async () => {
    const h = fixture(); h.music.attach(h.runtime); await settle();
    h.tick(100); h.music.update({ ...frame, timeMs: 1300 }); await settle();
    expect(h.runtime.loop).toHaveBeenCalledTimes(1);
    h.music.update({ ...frame, track: "game", timeMs: 0 });
    expect(h.handles[0]!.stop).toHaveBeenCalledOnce(); await settle();
    expect(h.runtime.load).toHaveBeenLastCalledWith("game", expect.any(AbortSignal));
    h.music.update({ ...frame, track: "game", gameId: "next" }); await settle();
    expect(h.handles[1]!.stop).toHaveBeenCalledOnce();
    expect(h.runtime.load).toHaveBeenCalledTimes(2);
    h.music.detach();
  });
  it("pause, seek, rate, loop offset and mute never leave the old loop", async () => {
    const h = fixture(); h.music.attach(h.runtime); await settle();
    h.music.update({ ...frame, playing: false, timeMs: 4500, seekId: 1 });
    expect(h.handles[0]!.stop).toHaveBeenCalledOnce();
    expect(h.runtime.loop).toHaveBeenCalledTimes(1);
    h.music.update({ ...frame, timeMs: 14500, seekId: 1, rate: 2 }); await settle();
    expect(h.runtime.loop).toHaveBeenLastCalledWith({ duration: 10 }, 4.5, 2);
    h.music.setEnabled(false); expect(h.handles[1]!.stop).toHaveBeenCalledOnce();
    h.music.setEnabled(true); await settle();
    expect(h.runtime.loop).toHaveBeenCalledTimes(3);
    h.music.setVolume(2); expect(h.runtime.volume).toHaveBeenLastCalledWith(1);
    h.music.setVolume(NaN); expect(h.runtime.volume).toHaveBeenLastCalledWith(0);
    h.music.detach(); expect(h.handles[2]!.stop).toHaveBeenCalledOnce();
  });
  it("ignores late decode from previous scene and detached context", async () => {
    const h = fixture(); const old = deferred<{ duration: number }>();
    vi.mocked(h.runtime.load).mockReturnValueOnce(old.promise);
    h.music.attach(h.runtime);
    const signal = vi.mocked(h.runtime.load).mock.calls[0]![1];
    h.music.update({ ...frame, track: "game" }); await settle();
    expect(signal.aborted).toBe(true);
    old.resolve({ duration: 5 }); await settle();
    expect(h.runtime.loop).toHaveBeenCalledTimes(1);
    h.music.detach(); expect(h.handles[0]!.stop).toHaveBeenCalledOnce();
  });
  it("music decode failure keeps speech enabled and can retry", async () => {
    const h = fixture(); const voice = harness();
    Object.assign(voice.runtime, { music: h.runtime });
    vi.mocked(h.runtime.load).mockRejectedValueOnce(new Error("private URL"));
    voice.audio.update(makeFrame(200)); await voice.audio.enable(click);
    await settle();
    expect(voice.audio.getSnapshot()).toEqual({ mode: "enabled", issue: null });
    expect(voice.runtime.voice).toHaveBeenCalledOnce();
    expect(voice.audio.music.getSnapshot().issue).toBe(MUSIC_FAILURE);
    voice.audio.music.setEnabled(false); voice.audio.music.setEnabled(true);
    await settle(); expect(voice.audio.music.getSnapshot().issue).toBeNull();
    voice.audio.mute(); expect(h.handles[0]!.stop).toHaveBeenCalledOnce();
    voice.audio.dispose();
  });
  it("treats a music gain failure as local and resumes speech normally", async () => {
    const h = fixture(); const voice = harness();
    Object.assign(voice.runtime, { music: h.runtime });
    vi.mocked(h.runtime.volume).mockImplementation(() => { throw Error("gain"); });
    voice.audio.update(makeFrame(200)); await voice.audio.enable(click);
    expect(voice.audio.getSnapshot()).toEqual({ mode: "enabled", issue: null });
    expect(voice.audio.music.getSnapshot().issue).toBe(MUSIC_FAILURE);
    voice.audio.dispose();
  });
  it("disposal stops music and removes subscriptions before late preference changes",
    async () => {
      const h = fixture(); const changed = vi.fn();
      h.music.attach(h.runtime); await settle();
      h.music.subscribe(changed); h.music.dispose();
      h.music.setEnabled(false); h.music.setVolume(.4);
      expect(changed).not.toHaveBeenCalled();
      expect(h.handles[0]!.stop).toHaveBeenCalledOnce();
    });
});
