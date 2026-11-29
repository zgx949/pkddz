/** One bounded voice per action; pending decodes are cancelled on every reset. */
import type { BidActionState } from "../../timeline/showmatch-state";
import type { AudioRuntime, DecodedAudio, SoundHandle } from "./types";
export class BidVoices {
  private generation = 0;
  private handles = new Set<SoundHandle>();
  private abort = new AbortController();
  private buffers = new Map<string, Promise<DecodedAudio>>();
  constructor(private runtime: AudioRuntime,
    private position: () => { time: number; rate: number; playing: boolean },
    private fail: () => void) {}
  prepare(): void {
    ["call", "no_call", "rob", "no_rob"].forEach((action) => {
      const path = `bid:${action}`;
      const promise = this.runtime.load(path, this.abort.signal);
      this.buffers.set(path, promise);
      void promise.catch(() => { if (!this.abort.signal.aborted) this.fail(); });
    });
  }
  play(action: BidActionState): void {
    const generation = this.generation;
    const loaded = this.buffers.get(`bid:${action.clip.payload.action}`);
    if (!loaded) return;
    void loaded.then((data) => {
      if (generation !== this.generation || this.abort.signal.aborted) return;
      const position = this.position();
      const offset = (position.time - action.clip.start_ms) / 1000;
      const duration = Math.min(data.duration, action.clip.duration_ms / 1000) - offset;
      if (!position.playing || this.runtime.state !== "running"
        || offset < 0 || duration <= 0) return;
      const handle = this.runtime.voice(data, { offset, duration,
        rate: position.rate, volume: .9 });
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
