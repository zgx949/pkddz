/** Native adapter test graph; only music AudioParam operations may be faulted. */
import { vi } from "vitest";
import { createBrowserAudio } from "../../../src/audio/transport/native";
import { makeFrame, voiceClip } from "../test-support";
import type { AudioFrame, DecodedAudio } from "../../../src/audio/types";

export type Automation = "hold" | "ramp";
export class FaultSource {
  buffer: AudioBuffer | null = null;
  loop = false;
  playbackRate = { value: 1 };
  onended: (() => void) | null = null;
  gain: FaultGain | null = null;
  start = vi.fn();
  stop = vi.fn();
  disconnect = vi.fn();
  connect(gain: FaultGain) { this.gain = gain; gain.music = this.loop; }
  finish() { this.onended?.(); }
}
export class FaultGain {
  music = false;
  connect = vi.fn();
  disconnect = vi.fn();
  constructor(private context: FaultContext) {}
  private automation(kind: Automation) {
    if (this.music && this.context.fault === kind) {
      ++this.context.failures; throw new Error("Music automation fault");
    }
  }
  gain = {
    value: 0,
    cancelAndHoldAtTime: vi.fn((_time: number) => this.automation("hold")),
    linearRampToValueAtTime: vi.fn((_value: number, _time: number) =>
      this.automation("ramp")),
  };
}
export class FaultContext extends EventTarget {
  state = "running";
  currentTime = 1;
  destination = {};
  sources: FaultSource[] = [];
  gains: FaultGain[] = [];
  fault: Automation | null = null;
  failures = 0;
  resume = vi.fn(async () => { this.currentTime += .01; });
  close = vi.fn(async () => {
    this.state = "closed"; this.dispatchEvent(new Event("statechange"));
  });
  createBufferSource() {
    const source = new FaultSource(); this.sources.push(source); return source;
  }
  createGain() {
    const gain = new FaultGain(this); this.gains.push(gain); return gain;
  }
}

export function nativeHarness() {
  const context = new FaultContext();
  vi.stubGlobal("AudioContext", function () { return context; });
  const runtime = createBrowserAudio();
  const data: DecodedAudio = { buffer: {} as AudioBuffer, duration: 3 };
  runtime.load = vi.fn(async () => data);
  Object.assign(runtime.music!, { load: vi.fn(async () => data) });
  return { context, runtime, data };
}
export function frame(time: number, options: {
  voice?: boolean; playing?: boolean; seek?: number;
} = {}): AudioFrame {
  const playing = options.playing ?? true;
  const seekId = options.seek ?? 0;
  const clips = [];
  if (options.voice) clips.push(voiceClip());
  return makeFrame(time, { playing, seekId, music: {
    track: "game", timeMs: time, playing, rate: 1,
    gameId: "audio-fixture", seekId,
  } }, clips);
}
export async function flush() {
  for (let index = 0; index < 16; ++index) await Promise.resolve();
}
