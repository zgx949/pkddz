/** Music uses the existing context and a separate gain; speech is untouched. */
import type { DecodedAudio, SoundHandle } from "../types";
import { readMusic } from "./media";
import type { MusicRuntime, MusicTrack } from "./types";

const HEADROOM = .35;
const DUCK = .2;
const ATTACK = .04;
const RELEASE = .35;

function loopSource(context: AudioContext, source: AudioBufferSourceNode,
  bus: GainNode, offset: number): SoundHandle {
  let finish = () => {};
  const ended = new Promise<void>((resolve) => { finish = resolve; });
  let stopped = false;
  const stop = () => {
    if (stopped) return;
    stopped = true; source.onended = null;
    try { source.stop(); } finally {
      source.disconnect(); bus.disconnect(); source.buffer = null; finish();
    }
  };
  source.onended = stop;
  try { source.start(context.currentTime, offset); }
  catch (error) { stop(); throw error; }
  return { ended, stop };
}

class NativeMusic implements MusicRuntime {
  private level = .12;
  private gain: GainNode | null = null;
  private voices = new Set<SoundHandle>();
  constructor(private context: AudioContext) {}
  private adjust(seconds: number) {
    if (!this.gain || this.context.state === "closed") return;
    const param = this.gain.gain;
    const now = this.context.currentTime;
    let target = this.level * HEADROOM;
    if (this.voices.size) target *= DUCK;
    param.cancelAndHoldAtTime(now);
    param.linearRampToValueAtTime(target, now + seconds);
  }
  async load(track: MusicTrack, signal: AbortSignal) {
    const bytes = await readMusic(track, signal);
    if (signal.aborted) throw new Error("Music cancelled");
    const buffer = await this.context.decodeAudioData(bytes);
    return { buffer, duration: buffer.duration };
  }
  loop(data: DecodedAudio, offset: number, rate: number): SoundHandle {
    if (!data.buffer) throw new Error("Music buffer unavailable");
    const source = this.context.createBufferSource();
    const bus = this.context.createGain();
    this.gain = bus; bus.gain.value = 0;
    source.buffer = data.buffer; source.loop = true;
    source.playbackRate.value = rate;
    source.connect(bus); bus.connect(this.context.destination);
    const handle = loopSource(this.context, source, bus, offset);
    try { this.adjust(.08); }
    catch (error) { handle.stop(); throw error; }
    void handle.ended.then(() => { if (this.gain === bus) this.gain = null; });
    return handle;
  }
  volume(value: number) { this.level = value; this.adjust(.08); }
  speech(handle: SoundHandle) {
    this.voices.add(handle); this.adjust(ATTACK);
    void handle.ended.then(() => { this.voices.delete(handle); this.adjust(RELEASE); });
  }
}

export function createNativeMusic(context: AudioContext) {
  const music = new NativeMusic(context);
  return { music: { load: music.load.bind(music), loop: music.loop.bind(music),
    volume: music.volume.bind(music) }, speech: music.speech.bind(music) };
}
