import { act, renderHook } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ArenaPlayback } from "../../../src/arena/view/playback";
import { useArenaAudio } from "../../../src/arena/view/use-arena-audio";
import { useShowmatchAudio } from "../../../src/showmatch/view/use-showmatch-audio";
import { ShowmatchPlayback } from "../../../src/showmatch/view/playback";
import { timeline } from "../../arena/test-support";
import { fullTimeline } from "../../timeline/showmatch-test-support";
import { click, fakeHandle, harness, settle } from "../../audio/test-support";
it.each(["classic", "happy"])("%s returns from a failed/paused/stopped game to lobby music on the existing owner", async (mode) => {
  const h = harness();
  const musicLoad = vi.fn(async () => ({ duration: 20 }));
  const loop = vi.fn(() => fakeHandle());
  Object.assign(h.runtime, { music: { load: musicLoad, loop, volume: vi.fn() } });
  const classic = new ArenaPlayback(() => 0); classic.accept(timeline());
  const happy = new ShowmatchPlayback(() => 0); happy.accept(fullTimeline(), true);
  const options = { available: () => true, audioFactory: h.audioFactory, clock: () => 0 };
  const hook = renderHook(({ idle }) => mode === "classic"
    ? useArenaAudio(classic.getSnapshot(), classic, !idle, { ...options, lobbyMusic: idle })
    : useShowmatchAudio(happy.getSnapshot(), !idle, { ...options, lobbyMusic: idle }),
  { initialProps: { idle: false } });
  await act(async () => { await hook.result.current.enable(click); await settle(); });
  const calls = loop.mock.calls.length;
  hook.rerender({ idle: true }); await act(settle);
  expect(musicLoad).toHaveBeenLastCalledWith("lobby", expect.any(AbortSignal));
  expect(h.audioFactory).toHaveBeenCalledOnce();
  const latest = loop.mock.results.at(-1)!.value;
  hook.rerender({ idle: true }); await act(settle);
  expect(latest.stop).not.toHaveBeenCalled();
  act(() => hook.result.current.music?.setEnabled(false));
  expect(latest.stop).toHaveBeenCalledOnce();
  const count = loop.mock.calls.length;
  hook.rerender({ idle: true }); await act(settle); expect(loop).toHaveBeenCalledTimes(count);
  act(() => hook.result.current.mute());
  hook.rerender({ idle: true }); await act(settle); expect(loop).toHaveBeenCalledTimes(count);
  expect(calls).toBeGreaterThanOrEqual(0);
  hook.unmount(); h.audio.dispose();
});
