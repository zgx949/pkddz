/** Lazy browser WebAudio adapter; construction occurs only after trusted unlock. */
import { readLocalAudio } from "./media";
import { cueNotes, type Note } from "../voices/synthesis";
import type {
  AudioRuntime, CueName, DecodedAudio, SoundHandle, VoiceRequest,
} from "../types";
import { audioVolume } from "../types";
import { createNativeMusic } from "../bgm/native";

const RESUME_TIMEOUT_MS = 5000;
const RESUME_POLL_MS = 20;

/** Running can precede the device clock; one attempt owns its entire deadline. */
class ResumeAttempt {
  readonly promise: Promise<void>;
  private resolve = () => {};
  private reject: (error: Error) => void = () => {};
  private active = true;
  private nativeDone = false;
  private observedRunning = false;
  private baseline = 0;
  private poll: ReturnType<typeof setInterval> | null = null;
  private deadline: ReturnType<typeof setTimeout> | null = null;

  constructor(private readonly context: AudioContext) {
    this.promise = new Promise((resolve, reject) => {
      this.resolve = resolve; this.reject = reject;
    });
  }

  start(): void {
    this.baseline = this.context.currentTime;
    if (!Number.isFinite(this.baseline)) { this.fail(); return; }
    this.observedRunning = this.context.state === "running";
    this.deadline = setTimeout(this.fail, RESUME_TIMEOUT_MS);
    this.poll = setInterval(() => this.observe(), RESUME_POLL_MS);
    this.context.addEventListener("statechange", this.changed);
    try {
      void this.context.resume().then(() => {
        if (!this.active) return;
        this.nativeDone = true; this.observe();
      }, this.fail);
    } catch { this.fail(); }
  }

  cancel = (): void => { this.fail(); };
  private changed = (): void => { this.observe(true); };
  private fail = (): void => {
    this.finish(new Error("Local audio resume unavailable"));
  };

  private observe(changed = false): void {
    if (!this.active) return;
    const state = this.context.state;
    const time = this.context.currentTime;
    if (!Number.isFinite(time)) { this.fail(); return; }
    if (state === "running") {
      this.observedRunning = true;
      if (this.nativeDone && time > this.baseline) this.finish();
      return;
    }
    // The initial suspended input may wait for native resume, never beyond 5s.
    if (changed || this.nativeDone || this.observedRunning || state !== "suspended")
      this.fail();
  }

  private finish(error?: Error): void {
    if (!this.active) return;
    this.active = false;
    if (this.poll !== null) clearInterval(this.poll);
    if (this.deadline !== null) clearTimeout(this.deadline);
    this.context.removeEventListener("statechange", this.changed);
    if (error) { this.reject(error); return; }
    this.resolve();
  }
}

/** Close cancels readiness permanently; failed context.close remains retryable. */
class NativeResume {
  private pending: ResumeAttempt | null = null;
  private closed = false;
  constructor(private readonly context: AudioContext) {}

  resume = (): Promise<void> => {
    if (this.closed || this.context.state === "closed")
      return Promise.reject(new Error("Local audio context closed"));
    if (this.pending) return this.pending.promise;
    const attempt = new ResumeAttempt(this.context);
    this.pending = attempt;
    const clear = () => { if (this.pending === attempt) this.pending = null; };
    void attempt.promise.then(clear, clear);
    attempt.start();
    return attempt.promise;
  };

  close(): void {
    this.closed = true;
    this.pending?.cancel(); this.pending = null;
  }
}

/** Render and jsdom never construct contexts, load files, or synthesize nodes. */
export function browserAudioAvailable(): boolean {
  if (typeof window === "undefined" || typeof AudioContext === "undefined") {
    return false;
  }
  if (/jsdom/i.test(navigator.userAgent)) return false;
  return new URLSearchParams(location.search).get("render") !== "1";
}

function sourceHandle(
  source: AudioScheduledSourceNode, gain: GainNode, cleanup: () => void,
): SoundHandle {
  let released = false;
  let resolveEnded: () => void = () => {};
  const ended = new Promise<void>((resolve) => { resolveEnded = resolve; });
  const release = () => {
    if (released) return;
    released = true;
    source.onended = null;
    source.disconnect(); gain.disconnect(); cleanup(); resolveEnded();
  };
  source.onended = release;
  return { ended, stop() {
    if (released) return;
    try { source.stop(); } finally { release(); }
  } };
}

function startVoice(
  context: AudioContext, data: DecodedAudio, request: VoiceRequest,
): SoundHandle {
  if (!data.buffer) throw new Error("Missing decoded audio");
  const source = context.createBufferSource();
  const gain = context.createGain();
  source.buffer = data.buffer;
  source.playbackRate.value = request.rate;
  gain.gain.value = audioVolume(request.volume) * 0.72;
  source.connect(gain); gain.connect(context.destination);
  const handle = sourceHandle(source, gain, () => { source.buffer = null; });
  try { source.start(context.currentTime, request.offset, request.duration); }
  catch (error) { handle.stop(); throw error; }
  return handle;
}

/** Ownership is registered before the optional music observer runs. */
function observeVoice(handle: SoundHandle,
  background: ReturnType<typeof createNativeMusic>): SoundHandle {
  try { background.speech(handle); }
  catch { background.fail(); }
  return handle;
}

function startNote(
  context: AudioContext, note: Note, volume: number, rate: number,
): SoundHandle {
  const source = context.createOscillator();
  const gain = context.createGain();
  const start = context.currentTime + note.at / rate;
  const end = start + note.duration / rate;
  source.type = note.type;
  source.frequency.setValueAtTime(note.frequency, start);
  source.frequency.exponentialRampToValueAtTime(note.endFrequency, end);
  gain.gain.setValueAtTime(0, start);
  gain.gain.linearRampToValueAtTime(volume * 0.035, start + 0.004 / rate);
  gain.gain.exponentialRampToValueAtTime(0.00001, end);
  source.connect(gain); gain.connect(context.destination);
  const handle = sourceHandle(source, gain, () => {});
  try { source.start(start); source.stop(end); }
  catch (error) { handle.stop(); throw error; }
  return handle;
}

/** Caller owns this context and must close it when muted or unmounted. */
export function createBrowserAudio(
  loader: typeof readLocalAudio = readLocalAudio,
): AudioRuntime {
  const context = new AudioContext();
  const readiness = new NativeResume(context);
  const background = createNativeMusic(context);
  const nodes = new Set<SoundHandle>();
  const track = (handle: SoundHandle) => {
    nodes.add(handle);
    void handle.ended.then(() => { nodes.delete(handle); });
    return handle;
  };
  return {
    music: { ...background.music, loop: (data, offset, rate) =>
      track(background.music.loop(data, offset, rate)) },
    get state() { return context.state; },
    resume: readiness.resume,
    async close() {
      readiness.close();
      nodes.forEach((node) => { node.stop(); }); nodes.clear();
      if (context.state !== "closed") await context.close();
    },
    async load(path, signal) {
      const bytes = await loader(path, signal);
      const buffer = await context.decodeAudioData(bytes);
      return { buffer, duration: buffer.duration };
    },
    voice: (data, request) =>
      observeVoice(track(startVoice(context, data, request)), background),
    cue(name: CueName, volume: number, rate: number) {
      const notes = cueNotes(name).map((note) =>
        track(startNote(context, note, volume, rate)));
      return {
        ended: Promise.all(notes.map((note) => note.ended)).then(() => {}),
        stop() { notes.forEach((note) => { note.stop(); }); },
      };
    },
  };
}
