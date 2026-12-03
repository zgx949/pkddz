/** One bounded voice per action; pending decodes are cancelled on every reset. */
import type { BidActionState } from "../../timeline/showmatch-state";
import type { AudioRuntime, DecodedAudio, SoundHandle } from "../types";
import { audioVolume } from "../types";

const PROFILE_GROUP: Readonly<Record<string, number>> = { playful: 0, tvb: 1, sichuan: 2 };
export function bidVoicePath(seat: number, action: string, profiles?: readonly string[]): string {
  const physical = Number.isInteger(seat) && seat >= 0 && seat < 3 ? seat : 0;
  const profile = profiles?.[physical];
  const group = profile === undefined ? physical : PROFILE_GROUP[profile];
  if (group === undefined) throw new Error("Unknown bid voice profile");
  return `bid:${group}:${action}`;
}

export class BidVoices {
  private generation = 0;
  private handles = new Set<SoundHandle>();
  private abort = new AbortController();
  private buffers = new Map<string, Promise<DecodedAudio>>();
  constructor(private runtime: AudioRuntime,
    private position: () => { time: number; rate: number; playing: boolean },
    private fail: () => void, private volume = .9) {}
  prepare(): void {
    [0, 1, 2].flatMap((seat) => ["call", "no_call", "rob", "no_rob"]
      .map((action) => bidVoicePath(seat, action))).forEach((path) => {
      const promise = this.runtime.load(path, this.abort.signal);
      this.buffers.set(path, promise);
      void promise.catch(() => { if (!this.abort.signal.aborted) this.fail(); });
    });
  }
  play(action: BidActionState, profiles?: readonly string[]): void {
    const generation = this.generation;
    const loaded = this.buffers.get(bidVoicePath(action.clip.payload.physical_seat,
      action.clip.payload.action, profiles));
    if (!loaded) return;
    void loaded.then((data) => {
      if (generation !== this.generation || this.abort.signal.aborted) return;
      const position = this.position();
      const elapsed = position.time - action.clip.start_ms;
      const offset = elapsed <= 100 ? 0 : elapsed / 1000;
      const duration = data.duration - offset;
      if (!position.playing || this.runtime.state !== "running"
        || elapsed >= action.clip.duration_ms || offset < 0 || duration <= 0) return;
      const handle = this.runtime.voice(data, { offset, duration,
        rate: position.rate, volume: audioVolume(this.volume) });
      this.handles.add(handle);
      void handle.ended.then(() => this.handles.delete(handle));
    }).catch(() => { if (generation === this.generation) this.fail(); });
  }
  clear(): void {
    ++this.generation;
    this.handles.forEach((handle) => handle.stop()); this.handles.clear();
  }
  dispose(): void { this.clear(); this.abort.abort(); this.buffers.clear(); }
}
