/** Serial poll ownership and one-shot writes; uncertain creation stays locked. */
import type { ShowmatchCreate, ShowmatchLive, ShowmatchServiceStatus,
  ShowmatchStatus } from "../../shared/types";
import type { ArenaStatus, BudgetInput, Control } from "../../arena/session/types";
import type { PollClock } from "../../arena/session/controller";
import type { ShowmatchApi } from "../../api/showmatch/api";
import { ShowmatchError } from "./decode";
import { ShowmatchFacts } from "./facts";
export interface ShowmatchSnapshot {
  service: ShowmatchServiceStatus | null;
  config: ArenaStatus | null;
  live: ShowmatchLive | null;
  game: string | null;
  connection: "checking" | "ready" | "disabled" | "failed";
  busy: boolean;
  uncertain: boolean;
  error: string;
  controlError?: string;
}
const CLOCK: PollClock = {
  later: (callback, delay) => setTimeout(callback, delay),
  clear: (handle) => clearTimeout(handle),
};
export class ShowmatchController {
  private snapshot: ShowmatchSnapshot = { service: null, config: null, live: null,
    game: null, connection: "checking", busy: false, uncertain: false, error: "" };
  private facts = new ShowmatchFacts();
  private listeners = new Set<() => void>();
  private generation = 0;
  private active = false;
  private pending: AbortController | null = null;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private uncertainGame: string | null = null;
  private uncertainAction: Control | "create" = "create";
  private createdGame: string | null = null;
  constructor(private api: ShowmatchApi, private clock = CLOCK) {}
  get createdGameId() { return this.createdGame; }
  getSnapshot = () => this.snapshot;
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  };
  private patch(update: Partial<ShowmatchSnapshot>): void {
    this.snapshot = { ...this.snapshot, ...update };
    this.listeners.forEach((listener) => listener());
  }
  private cancel(): void {
    ++this.generation;
    this.pending?.abort();
    if (this.timer !== null) this.clock.clear(this.timer);
    this.timer = null;
  }
  start = () => { if (!this.active) { this.active = true; void this.poll(); } };
  stop = () => { this.active = false; this.cancel(); };
  reconnect = () => {
    if (this.snapshot.busy) return;
    this.cancel();
    if (this.active) void this.poll();
  };
  watch = () => {
    if (this.snapshot.busy) return;
    this.cancel();
    this.patch({ game: this.snapshot.service?.active?.game_id ?? null, live: null });
    if (this.active) void this.poll();
  };
  private current(generation: number): boolean {
    return this.active && generation === this.generation;
  }
  private async read(signal: AbortSignal, generation: number): Promise<void> {
    const service = await this.api.status(signal);
    if (!this.current(generation)) return;
    const game = this.snapshot.game ?? service.active?.game_id ?? null;
    let uncertain = this.snapshot.uncertain;
    if (uncertain && this.confirmed(service.active)) uncertain = false;
    this.patch({ service, game, uncertain });
    const config = await this.api.config(signal);
    if (!this.current(generation)) return;
    let controlError = "";
    if (config.spending_blocked || config.spent_usd === null)
      controlError = this.snapshot.controlError ?? "";
    this.patch({ config, controlError });
    if (game) {
      const incoming = await this.api.live(game, signal);
      if (!this.current(generation)) return;
      this.patch({ live: this.facts.accept(incoming, this.snapshot.live) });
    }
    let error = controlError || this.snapshot.live?.error || "";
    if (uncertain) error = "操作结果待核对，请勿重复开始";
    this.patch({ connection: "ready", error });
  }
  private confirmed(status: ShowmatchStatus | null): boolean {
    if (!status) return false;
    if (this.uncertainAction === "create")
      return status.game_id !== this.uncertainGame;
    const expected = { pause: "paused", resume: "running", stop: "stopped" };
    if (status.game_id !== this.uncertainGame) return false;
    return status.status === expected[this.uncertainAction]
      || ["running", "paused", "error", "finished", "stopped"].includes(status.status);
  }
  private async poll(): Promise<void> {
    if (!this.active) return;
    const generation = this.generation;
    const pending = new AbortController();
    this.pending = pending;
    const timeout = this.clock.later(() => pending.abort(), 10000);
    try { await this.read(pending.signal, generation); }
    catch (error) { if (this.current(generation)) this.failure(error); }
    finally { this.clock.clear(timeout); }
    if (!this.current(generation)) return;
    this.timer = this.clock.later(() => void this.poll(), 500);
  }
  private failure(error: unknown): void {
    let message = "叫抢服务连接失败，正在重试";
    let connection: ShowmatchSnapshot["connection"] = "failed";
    if (error instanceof ShowmatchError) {
      message = error.message;
      if (error.code === 404) connection = "disabled";
    }
    this.patch({ connection, error: message });
  }
  private async write(operation: (signal: AbortSignal) => Promise<ShowmatchStatus>,
    action: Control | "create"): Promise<void> {
    if (!this.active || this.snapshot.busy || this.snapshot.uncertain) return;
    this.cancel();
    const generation = this.generation;
    const pending = new AbortController();
    this.pending = pending;
    this.patch({ busy: true, error: "", controlError: "" });
    try {
      const result = await this.deadline(operation, pending);
      if (this.current(generation)) this.written(result, action);
    } catch (error) {
      if (this.current(generation)) {
        this.uncertainGame = this.snapshot.service?.active?.game_id ?? null;
        this.uncertainAction = action;
        this.patch({ uncertain: !(error instanceof ShowmatchError && error.rejected) });
        this.failure(error);
      }
    } finally {
      if (this.current(generation)) {
        this.patch({ busy: false });
        void this.poll();
      }
    }
  }
  private async deadline(operation: (signal: AbortSignal) => Promise<ShowmatchStatus>,
    pending: AbortController): Promise<ShowmatchStatus> {
    let timeout: ReturnType<typeof setTimeout> | null = null;
    const expired = new Promise<never>((_, reject) => {
      timeout = this.clock.later(() => {
        pending.abort(); reject(new ShowmatchError("操作超时，结果待核对"));
      }, 10000);
    });
    try { return await Promise.race([operation(pending.signal), expired]); }
    finally { if (timeout !== null) this.clock.clear(timeout); }
  }
  private written(status: ShowmatchStatus, action: Control | "create"): void {
    if (action === "create") {
      this.createdGame = status.game_id;
      this.patch({ game: status.game_id, live: null });
    }
    this.patch({ service: { enabled: true, active: status }, connection: "ready" });
  }
  create = (input: ShowmatchCreate) =>
    this.write((signal) => this.api.create(input, signal), "create");
  saveBudget = async (input: BudgetInput, signal: AbortSignal): Promise<ArenaStatus> => {
    if (this.snapshot.busy) throw new Error("当前操作尚未完成，请稍后保存预算");
    this.cancel();
    const generation = this.generation;
    this.patch({ busy: true });
    try {
      const config = await this.api.budget(input, signal);
      if (this.current(generation)) {
        this.patch({ config });
        if (!config.budget_limit_enabled) this.patch({ controlError: "", error: "" });
      }
      return config;
    } finally {
      if (this.current(generation)) {
        this.patch({ busy: false }); void this.poll();
      }
    }
  };
  reconcile = async (): Promise<void> => {
    if (!this.active || this.snapshot.busy || this.snapshot.uncertain) return;
    this.cancel();
    const generation = this.generation;
    const request = new AbortController();
    this.pending = request;
    const timer = this.clock.later(() => request.abort(), 10000);
    let phase = "stop";
    this.patch({ busy: true, error: "", controlError: "" });
    try {
      const active = this.snapshot.service?.active;
      if (active && ["running", "paused", "error"].includes(active.status)) {
        const stopped = await this.api.control(active.game_id, "stop", request.signal);
        if (!this.current(generation)) return;
        this.patch({ service: { enabled: true, active: stopped } });
      }
      phase = "reconcile";
      const config = await this.api.reconcile(request.signal);
      if (this.current(generation)) this.patch({ config, error: "" });
    } catch {
      if (this.current(generation)) this.recoveryFailed(phase);
    } finally {
      this.clock.clear(timer);
      if (this.current(generation)) {
        this.patch({ busy: false }); void this.poll();
      }
    }
  };
  private recoveryFailed(phase: string): void {
    let error = "解封尚未完成：停止本场失败，请核对连接并重试停止";
    if (phase === "reconcile") error = "解封尚未完成：账本核销失败，请核对连接后重试解封";
    this.patch({ error, controlError: error });
  }
  control = (action: Control) => {
    const game = this.snapshot.game;
    if (!game || this.snapshot.live?.status === "history_readonly")
      return Promise.resolve();
    return this.write((signal) => this.api.control(game, action, signal), action);
  };
}
