/** Music uses the existing context and a separate gain; speech is untouched. */
import type { SoundHandle } from "../types";
import { readMusic } from "./media";
import type { MusicRuntime } from "./types";

const HEADROOM = .35;
const DUCK = .2;
const ATTACK = .04;
const RELEASE = .35;

export function createNativeMusic(context: AudioContext) {
  let level = .12;
  let gain: GainNode | null = null;
  const voices = new Set<SoundHandle>();
  const adjust = (seconds: number) => {
    if (!gain || context.state === "closed") return;
    const param = gain.gain;
    const now = context.currentTime;
    let target = level * HEADROOM;
    if (voices.size) target *= DUCK;
    param.cancelAndHoldAtTime(now);
    param.linearRampToValueAtTime(target, now + seconds);
  };
  const music: MusicRuntime = {
    async load(track, signal) {
      const bytes = await readMusic(track, signal);
      if (signal.aborted) throw new Error("Music cancelled");
      const buffer = await context.decodeAudioData(bytes);
      return { buffer, duration: buffer.duration };
    },
    loop(data, offset, rate) {
      if (!data.buffer) throw new Error("Music buffer unavailable");
      const source = context.createBufferSource();
      const bus = context.createGain();
      gain = bus; bus.gain.value = 0;
      source.buffer = data.buffer; source.loop = true;
      source.playbackRate.value = rate;
      source.connect(bus); bus.connect(context.destination);
      let finish = () => {};
      const ended = new Promise<void>((resolve) => { finish = resolve; });
      let stopped = false;
      const stop = () => {
        if (stopped) return;
        stopped = true;
        source.onended = null;
        try { source.stop(); } finally {
          source.disconnect(); bus.disconnect(); source.buffer = null;
          if (gain === bus) gain = null;
          finish();
        }
      };
      source.onended = stop;
      try { source.start(context.currentTime, offset); adjust(.08); }
      catch (error) { stop(); throw error; }
      return { ended, stop };
    },
    volume(value) { level = value; adjust(.08); },
  };
  return { music, speech(handle: SoundHandle) {
    voices.add(handle); adjust(ATTACK);
    void handle.ended.then(() => { voices.delete(handle); adjust(RELEASE); });
  } };
}
