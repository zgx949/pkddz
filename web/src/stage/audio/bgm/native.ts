/** Music uses the existing context and a separate gain; speech is untouched. */
import type { DecodedAudio, SoundHandle } from "../types";
import { readMusic } from "./media";
import type { MusicRuntime, MusicTrack } from "./types";

const HEADROOM = .35;
const DUCK = .2;
const ATTACK = .04;
const RELEASE = .35;

function loopSource(context: AudioContext, source: AudioBufferSourceNode,
  bus: GainNode, offset: number, release: () => void): SoundHandle {
  let finish = () => {};
  const ended = new Promise<void>((resolve) => { finish = resolve; });
  let stopped = false;
  const stop = () => {
    if (stopped) return;
    stopped = true; source.onended = null; release();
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
  private active: { bus: GainNode; handle: SoundHandle } | null = null;
  private voices = new Set<SoundHandle>();
  private failures = new Set<() => void>();
  private failed = false;
  constructor(private context: AudioContext) {}
  private adjust(seconds: number) {
    if (!this.active || this.context.state === "closed") return;
    const param = this.active.bus.gain;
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
    bus.gain.value = 0;
    source.buffer = data.buffer; source.loop = true;
    source.playbackRate.value = rate;
    source.connect(bus); bus.connect(this.context.destination);
    const handle = loopSource(this.context, source, bus, offset, () => {
      if (this.active?.bus === bus) this.active = null;
    });
    this.active = { bus, handle }; this.failed = false;
    try { this.adjust(.08); }
    catch (error) { this.fail(); throw error; }
    return handle;
  }
  volume(value: number) { this.level = value; this.adjust(.08); }
  onFailure(listener: () => void) {
    this.failures.add(listener);
    return () => { this.failures.delete(listener); };
  }
  /** Music failure and even a broken error subscriber must never escape speech. */
  fail() {
    const active = this.active; this.active = null;
    try { active?.handle.stop(); }
    catch { /* The source's finally has already released its bus and buffer. */ }
    if (this.failed) return;
    this.failed = true;
    [...this.failures].forEach((listener) => {
      try {
        void Promise.resolve(listener()).catch(() => {
          /* Music is already failed; an async error observer is isolated too. */
        });
      }
      catch { /* Music remains failed if an error observer cannot accept notice. */ }
    });
  }
  private observe(seconds: number) {
    try { this.adjust(seconds); }
    catch { this.fail(); }
  }
  speech(handle: SoundHandle) {
    this.voices.add(handle);
    const release = () => { this.voices.delete(handle); this.observe(RELEASE); };
    void handle.ended.then(release, release);
    this.observe(ATTACK);
  }
}

export function createNativeMusic(context: AudioContext) {
  const music = new NativeMusic(context);
  return { music: { load: music.load.bind(music), loop: music.loop.bind(music),
    volume: music.volume.bind(music), onFailure: music.onFailure.bind(music) },
    speech: music.speech.bind(music), fail: music.fail.bind(music) };
}
