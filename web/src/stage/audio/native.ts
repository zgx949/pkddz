/** Lazy browser WebAudio adapter; construction occurs only after trusted unlock. */
import { readLocalAudio } from "./media";
import { cueNotes, type Note } from "./synthesis";
import type {
  AudioRuntime, CueName, DecodedAudio, SoundHandle, VoiceRequest,
} from "./types";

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
  gain.gain.value = request.volume * 0.22;
  source.connect(gain); gain.connect(context.destination);
  const handle = sourceHandle(source, gain, () => { source.buffer = null; });
  try { source.start(context.currentTime, request.offset, request.duration); }
  catch (error) { handle.stop(); throw error; }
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
export function createBrowserAudio(): AudioRuntime {
  const context = new AudioContext();
  const nodes = new Set<SoundHandle>();
  const track = (handle: SoundHandle) => {
    nodes.add(handle);
    void handle.ended.then(() => { nodes.delete(handle); });
    return handle;
  };
  return {
    get state() { return context.state; },
    resume: () => context.resume(),
    async close() {
      nodes.forEach((node) => { node.stop(); }); nodes.clear();
      if (context.state !== "closed") await context.close();
    },
    async load(path, signal) {
      const bytes = await readLocalAudio(path, signal);
      const buffer = await context.decodeAudioData(bytes);
      return { buffer, duration: buffer.duration };
    },
    voice: (data, request) => track(startVoice(context, data, request)),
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
