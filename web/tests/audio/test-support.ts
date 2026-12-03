/** Deterministic local-only inputs and adapters for transport regressions. */
import { vi } from "vitest";
import type { Clip } from "../../src/shared/types";
import { evaluate } from "../../src/timeline/evaluate";
import { createStageAudio } from "../../src/audio/controller";
import type {
  AudioFrame, AudioOptions, AudioRuntime, DecodedAudio, SoundHandle,
} from "../../src/audio/types";

import { makeTimeline, voiceClip } from "./fixtures/input";
export { makeTimeline, voiceClip } from "./fixtures/input";

export const click = { type: "click", isTrusted: true };

export function makeFrame(
  time: number, overrides: Partial<AudioFrame> = {}, clips: Clip[] = [voiceClip()],
): AudioFrame {
  return {
    state: evaluate(makeTimeline(clips), time), playing: true, rate: 1, seekId: 0,
    identity: { gameId: "audio-fixture", revision: 1 }, ...overrides,
  };
}

export function deferred<T>() {
  let resolve: (value: T) => void = () => {};
  let reject: (value: unknown) => void = () => {};
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

export function fakeHandle(): SoundHandle {
  const end = deferred<void>();
  return { ended: end.promise, stop: vi.fn(() => { end.resolve(); }) };
}

export function harness(options: AudioOptions = {}) {
  let now = 0;
  const handles: SoundHandle[] = [];
  const runtime: AudioRuntime = {
    state: "running", resume: vi.fn(async () => {}), close: vi.fn(async () => {}),
    load: vi.fn(async () => ({ duration: 3 })),
    voice: vi.fn(() => { const h = fakeHandle(); handles.push(h); return h; }),
    cue: vi.fn(() => { const h = fakeHandle(); handles.push(h); return h; }),
  };
  const audioFactory = vi.fn(() => runtime);
  const audio = createStageAudio({
    available: () => true, audioFactory, clock: () => now,
    origin: "http://localhost:5173", ...options,
  });
  return { audio, runtime, audioFactory, handles,
    advance(ms: number) { now += ms; } };
}

export async function settle(): Promise<void> {
  await Promise.resolve(); await Promise.resolve(); await Promise.resolve();
}

export type { DecodedAudio };
