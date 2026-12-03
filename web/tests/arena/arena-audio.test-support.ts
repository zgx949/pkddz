/** Deterministic audio boundary around the real Arena transport and audio hook. */
import { act, renderHook } from "@testing-library/react";
import { useSyncExternalStore } from "react";
import { vi } from "vitest";
import type { AudioOptions, AudioRuntime, VoiceRequest } from "../../src/audio/types";
import { fakeHandle, settle } from "../audio/test-support";
import { ArenaPlayback } from "../../src/arena/view/playback";
import { timeline } from "./test-support";
import { useArenaAudio } from "../../src/arena/view/use-arena-audio";

export function audioTimeline(duration = 12000) {
  const value = timeline("3");
  value.duration_ms = duration;
  value.clips.forEach((clip) => { clip.duration_ms = duration; });
  value.clips.push({ id: "e2:audio:0", event_seq: 2, track: "audio:0",
    start_ms: 0, duration_ms: Math.min(2700, duration), payload: {
      src: "/media/audio/fixture-voice.wav", envelope: "/media/audio/local.env.json",
    } });
  return value;
}

export function audioHarness(options: AudioOptions = {}) {
  let now = 0;
  const player = new ArenaPlayback(() => now);
  const requests: VoiceRequest[] = [];
  const handles: ReturnType<typeof fakeHandle>[] = [];
  const runtime: AudioRuntime = {
    state: "running", resume: vi.fn(async () => {}), close: vi.fn(async () => {}),
    load: vi.fn(async () => ({ duration: 2.7 })),
    voice: vi.fn((_data, request) => {
      requests.push(request);
      const handle = fakeHandle(); handles.push(handle); return handle;
    }),
    cue: vi.fn(() => fakeHandle()),
  };
  const factory = vi.fn(() => runtime);
  const settings = { available: () => true, audioFactory: factory,
    clock: () => now, origin: "http://localhost:3000", ...options };
  player.accept(audioTimeline());
  const hook = renderHook(({ audible }) => {
    const view = useSyncExternalStore(player.subscribe, player.getSnapshot);
    return { view, audio: useArenaAudio(view, player, audible, settings) };
  }, { initialProps: { audible: true } });
  return { ...hook, player, runtime, factory, requests, handles,
    advance(ms: number) { act(() => { now += ms; player.tick(); }); },
    async enable() {
      await act(async () => {
        await hook.result.current.audio.enable({ type: "click", isTrusted: true });
        await settle();
      });
    },
  };
}
