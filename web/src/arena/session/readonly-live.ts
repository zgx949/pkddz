/** Read-only large-screen polling has no status selection or write operations. */
import { ArenaError } from "./decode";
import { ArenaFacts } from "../view/facts";
import type { ArenaApi, ArenaLive } from "./types";

export interface ReadOnlySnapshot {
  live: ArenaLive | null;
  error: string;
  checking: boolean;
}
export class ReadOnlyLive {
  private facts = new ArenaFacts();
  private snapshot: ReadOnlySnapshot = { live: null, error: "", checking: true };
  private listeners = new Set<() => void>();
  private pending: AbortController | null = null;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private generation = 0;
  private active = false;
  private failures = 0;
  constructor(
    private game: string | null,
    private api: Pick<ArenaApi, "live">,
  ) {}
  getSnapshot = (): ReadOnlySnapshot => this.snapshot;
  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };
  private publish(update: Partial<ReadOnlySnapshot>): void {
    this.snapshot = { ...this.snapshot, ...update };
    this.listeners.forEach((listener) => listener());
  }
  start = (): void => {
    if (this.active || this.game === null) return;
    this.active = true;
    void this.poll(this.generation);
  };
  stop = (): void => {
    this.active = false;
    this.generation++;
    this.pending?.abort();
    if (this.timer !== null) clearTimeout(this.timer);
  };
  private current(generation: number): boolean {
    return this.active && generation === this.generation;
  }
  private async poll(generation: number): Promise<void> {
    if (!this.current(generation) || this.game === null) return;
    const pending = new AbortController();
    this.pending = pending;
    const timeout = setTimeout(() => pending.abort(), 10000);
    try {
      const incoming = await this.api.live(this.game, pending.signal);
      if (!this.current(generation)) return;
      this.publish({
        live: this.facts.accept(incoming, this.snapshot.live),
        error: "",
        checking: false,
      });
      this.failures = 0;
    } catch (error: unknown) {
      if (!this.current(generation)) return;
      this.failures++;
      let message = "暂未获取到该对局信息，正在重试连接";
      if (error instanceof ArenaError && error.code !== 404) message = error.message;
      this.publish({ error: message, checking: false });
    } finally {
      clearTimeout(timeout);
    }
    if (!this.current(generation)) return;
    this.timer = setTimeout(
      () => {
        void this.poll(generation);
      },
      Math.min(8000, 500 * 2 ** this.failures),
    );
  }
}
