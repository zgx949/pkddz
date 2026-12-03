/** Retired runtimes stay owned until close succeeds; lifecycle calls retry. */
import type { AudioRuntime } from "../types";

interface RetiredRuntime {
  task: Promise<void> | null;
}

/** Per-controller ownership; never discovers other controllers' audio. */
export class RuntimeCleanup {
  private readonly retired = new Map<AudioRuntime, RetiredRuntime>();

  constructor(private readonly active: () => AudioRuntime | null) {}

  retain(runtime: AudioRuntime): void {
    if (!this.retired.has(runtime)) this.retired.set(runtime, { task: null });
  }

  retry(fail: () => void): void {
    this.retired.forEach((entry, runtime) => {
      if (entry.task || runtime === this.active()) return;
      this.close(runtime, entry, fail);
    });
  }

  private close(
    runtime: AudioRuntime, entry: RetiredRuntime, fail: () => void,
  ): void {
    let closing: Promise<void>;
    try { closing = runtime.close(); }
    catch { closing = Promise.reject(new Error("Local audio close failed")); }
    entry.task = closing.then(() => {
      this.retired.delete(runtime);
    }, fail).finally(() => { entry.task = null; });
  }
}
