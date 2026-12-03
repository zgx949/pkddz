/** Read capability only: the standalone screen never probes status or writes. */
import type { ShowmatchLive } from "../../shared/types";
import type { ShowmatchApi } from "../../api/showmatch/api";
import { ShowmatchFacts } from "./facts";
export interface ReadSnapshot {
  live: ShowmatchLive | null;
  error: string;
  checking: boolean;
}
export class ReadOnlyShowmatch {
  private snapshot: ReadSnapshot = { live: null, error: "", checking: true };
  private facts = new ShowmatchFacts();
  private listeners = new Set<() => void>();
  private pending: AbortController | null = null;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private generation = 0;
  private active = false;
  private failures = 0;
  constructor(private game: string | null, private api: Pick<ShowmatchApi, "live">) {}
  getSnapshot = () => this.snapshot;
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  };
  start = () => {
    if (this.active || !this.game) return;
    this.active = true;
    void this.poll(++this.generation);
  };
  stop = () => {
    this.active = false;
    ++this.generation;
    this.pending?.abort();
    if (this.timer !== null) clearTimeout(this.timer);
  };
  private publish(update: Partial<ReadSnapshot>): void {
    this.snapshot = { ...this.snapshot, ...update };
    this.listeners.forEach((listener) => listener());
  }
  private async poll(generation: number): Promise<void> {
    if (!this.active || !this.game || generation !== this.generation) return;
    const pending = new AbortController();
    this.pending = pending;
    const deadline = setTimeout(() => pending.abort(), 10000);
    try {
      const incoming = await this.api.live(this.game, pending.signal);
      if (!this.active || generation !== this.generation) return;
      this.publish({ live: this.facts.accept(incoming, this.snapshot.live),
        error: incoming.error ?? "", checking: false });
      this.failures = 0;
    } catch {
      if (!this.active || generation !== this.generation) return;
      this.failures++;
      this.publish({ checking: false, error: "直播读取未确认，画面已保留；正在重连" });
    } finally { clearTimeout(deadline); }
    if (!this.active || generation !== this.generation) return;
    this.timer = setTimeout(() => void this.poll(generation),
      Math.min(8000, 500 * 2 ** this.failures));
  }
}
