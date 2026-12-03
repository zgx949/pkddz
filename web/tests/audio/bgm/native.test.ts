/** Speech ducks only the separate music gain, including overlapping voices. */
import { expect, it, vi } from "vitest";
import { createNativeMusic } from "../../../src/audio/bgm/native";
import { fakeHandle, settle } from "../test-support";

function fixture() {
  const gain = { gain: { value: 0, cancelAndHoldAtTime: vi.fn(),
    linearRampToValueAtTime: vi.fn() }, connect: vi.fn(), disconnect: vi.fn() };
  const source = { buffer: null, loop: false, playbackRate: { value: 1 },
    connect: vi.fn(), disconnect: vi.fn(), start: vi.fn(), stop: vi.fn(),
    onended: null };
  const context = { state: "running", currentTime: 2, destination: {},
    createGain: () => gain, createBufferSource: () => source };
  const owner = createNativeMusic(context as unknown as AudioContext);
  const handle = owner.music.loop({ buffer: {} as AudioBuffer, duration: 10 }, 1, 2);
  return { ...owner, gain, source, handle };
}
function expectRamp(h: ReturnType<typeof fixture>, value: number, time: number) {
  const call = h.gain.gain.linearRampToValueAtTime.mock.lastCall!;
  expect(call[0]).toBeCloseTo(value, 8); expect(call[1]).toBe(time);
}
it("ramps attack and restores after the last real speech handle ends", async () => {
  const h = fixture();
  expectRamp(h, .042, 2.08);
  const first = fakeHandle(); const second = fakeHandle();
  h.speech(first); h.speech(second);
  expectRamp(h, .0084, 2.04);
  first.stop(); await settle();
  expectRamp(h, .0084, 2.35);
  second.stop(); await settle();
  expectRamp(h, .042, 2.35);
  expect(h.source.playbackRate.value).toBe(2);
  expect(h.source.start).toHaveBeenCalledWith(2, 1);
  h.handle.stop(); h.handle.stop();
  expect(h.source.stop).toHaveBeenCalledOnce();
  expect(h.source.disconnect).toHaveBeenCalledOnce();
  expect(h.source.buffer).toBeNull();
});
it("keeps a changed volume ducked and never changes a voice handle", async () => {
  const h = fixture(); const voice = fakeHandle(); h.speech(voice);
  h.music.volume(.5);
  expectRamp(h, .035, 2.08);
  expect(voice.stop).not.toHaveBeenCalled();
  h.handle.stop(); await settle(); voice.stop(); await settle();
  expect(h.source.stop).toHaveBeenCalledOnce();
});
