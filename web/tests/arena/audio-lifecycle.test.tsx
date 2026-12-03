/** Pause, tail extension, late decoding and page lifecycle use the real hook. */
import { act, cleanup, renderHook } from "@testing-library/react";
import { StrictMode, type ReactNode } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { deferred, settle } from "../audio/test-support";
import type { DecodedAudio } from "../../src/audio/types";
import { AUDIO_FAILURE } from "../../src/audio/types";
import { audioHarness, audioTimeline } from "./arena-audio.test-support";
import { usePlayback } from "../../src/arena/view/use-playback";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
it("does not resume a paused picture on a fresh same-rev packet", async () => {
  const h = audioHarness(); await h.enable(); h.advance(100);
  act(() => h.player.toggle());
  const next = audioTimeline(13000);
  act(() => h.player.accept(next)); h.advance(500);
  expect(h.result.current.view).toMatchObject({ time: 100, playing: false });
  expect(h.handles[0]!.stop).toHaveBeenCalledOnce();
  act(() => h.player.toggle()); await act(settle);
  expect(h.requests[1]!.offset).toBe(0.1);
  h.rerender({ audible: false }); h.advance(100);
  expect(h.handles[1]!.stop).toHaveBeenCalledOnce();
  const count = h.requests.length; h.advance(100);
  expect(h.requests).toHaveLength(count);
});
it("halts audio at the committed tail and continues when a new packet arrives",
  async () => {
    const h = audioHarness(); await h.enable();
    const short = audioTimeline(200);
    act(() => h.player.accept(short)); h.advance(200);
    expect(h.result.current.view).toMatchObject({ time: 200, playing: true });
    expect(h.handles[0]!.stop).toHaveBeenCalledOnce();
    act(() => h.player.accept(audioTimeline())); await act(settle);
    expect(h.result.current.view.time).toBe(200);
    expect(h.requests[1]!.offset).toBe(0.2);
  });
it("drops late decode on unmount and restores silent policy", async () => {
  const pending = deferred<DecodedAudio>();
  const h = audioHarness();
  vi.mocked(h.runtime.load).mockReturnValue(pending.promise);
  await h.enable();
  const signal = vi.mocked(h.runtime.load).mock.calls[0]![1];
  h.unmount();
  expect(signal.aborted).toBe(true);
  expect(h.runtime.close).toHaveBeenCalledOnce();
  expect(h.player.getSnapshot().presentationRate).toBe(8);
  await act(async () => { pending.resolve({ duration: 2.7 }); await settle(); });
  expect(h.runtime.voice).not.toHaveBeenCalled();
});
it("pagehide closes sound and pageshow returns to explicit muted unlock", async () => {
  const h = audioHarness(); await h.enable();
  act(() => window.dispatchEvent(new Event("pagehide")));
  expect(h.runtime.close).toHaveBeenCalledOnce();
  expect(h.player.getSnapshot().presentationRate).toBe(8);
  act(() => window.dispatchEvent(new Event("pageshow")));
  expect(h.result.current.audio.snapshot.mode).toBe("muted");
  expect(h.factory).toHaveBeenCalledOnce();
});
it("a media failure stays redacted and keeps later voices enabled", async () => {
  const h = audioHarness();
  vi.mocked(h.runtime.load).mockRejectedValue(new Error("secret URL /private/path"));
  await h.enable();
  expect(h.result.current.audio.snapshot).toEqual({
    mode: "enabled", issue: AUDIO_FAILURE,
  });
  expect(h.player.getSnapshot().presentationRate).toBe(1);
  expect(h.runtime.close).not.toHaveBeenCalled();
});
it("an interrupted context releases fixed policy without another unlock", async () => {
  const h = audioHarness(); await h.enable();
  Object.defineProperty(h.runtime, "state", { value: "suspended" });
  h.advance(100);
  expect(h.result.current.audio.snapshot).toEqual({
    mode: "muted", issue: AUDIO_FAILURE,
  });
  expect(h.player.getSnapshot().presentationRate).toBeGreaterThan(1);
  expect(h.factory).toHaveBeenCalledOnce();
});
it("StrictMode owns and cancels the real playback animation loop", () => {
  const callbacks = new Map<number, FrameRequestCallback>();
  let handle = 0;
  vi.spyOn(window, "requestAnimationFrame").mockImplementation((callback) => {
    callbacks.set(++handle, callback); return handle;
  });
  vi.spyOn(window, "cancelAnimationFrame").mockImplementation((id) => {
    callbacks.delete(id);
  });
  function wrapper({ children }: { children: ReactNode }) {
    return <StrictMode>{children}</StrictMode>;
  }
  const input = audioTimeline();
  const h = renderHook(() => usePlayback(input), { wrapper });
  expect(callbacks.size).toBe(1);
  expect(h.result.current.view.seekCommandId).toBe(0);
  h.unmount(); expect(callbacks.size).toBe(0);
});
