/** Bounded decoded LRU and shared fetches; cancellation never starts a voice. */
import type { AudioRuntime, DecodedAudio } from "../types";

export class DecodedCache {
  private readonly buffers = new Map<string, DecodedAudio>();
  private readonly pending = new Map<string, { abort: AbortController;
    promise: Promise<DecodedAudio> }>();
  constructor(private readonly runtime: AudioRuntime, private readonly limit = 128) {}

  load(path: string): Promise<DecodedAudio> {
    const cached = this.buffers.get(path);
    if (cached) {
      this.buffers.delete(path); this.buffers.set(path, cached);
      return Promise.resolve(cached);
    }
    const existing = this.pending.get(path);
    if (existing) return existing.promise;
    const abort = new AbortController();
    const promise = this.runtime.load(path, abort.signal).then((data) => {
      if (abort.signal.aborted) throw new Error("Audio generation expired");
      this.buffers.set(path, data);
      if (this.buffers.size > this.limit)
        this.buffers.delete(this.buffers.keys().next().value!);
      return data;
    });
    const finish = () => {
      if (this.pending.get(path)?.abort === abort) this.pending.delete(path);
    };
    void promise.then(finish, finish);
    this.pending.set(path, { abort, promise });
    return promise;
  }

  cancelPending(): void {
    this.pending.forEach(({ abort }) => abort.abort()); this.pending.clear();
  }
}
