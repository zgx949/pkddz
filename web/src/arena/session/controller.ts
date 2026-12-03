import type { ShowmatchRoles } from "../../shared/types";
/** One cancellable, sequential polling loop; mutations are never retried. */
import { ArenaError } from "./decode";
import { ArenaFacts } from "../view/facts";
import type { ArenaApi, ArenaLive, ArenaStatus, BudgetInput, Control, Players } from "./types";
import { writeDeadline } from "../../api/arena/write-deadline";

type WriteAction = Control | "create" | "reconcile";
interface UncertainWrite {
  action: WriteAction;
  game: string | null;
  message: string;
}

export interface ArenaSnapshot {
  status: ArenaStatus | null;
  live: ArenaLive | null;
  game: string | null;
  connection: "checking" | "ready" | "disabled" | "failed";
  busy: boolean;
  uncertainCreate: boolean;
  error: string;
}
export interface PollClock {
  later(callback: () => void, delay: number): ReturnType<typeof setTimeout>;
  clear(handle: ReturnType<typeof setTimeout>): void;
}
const browserPollClock: PollClock = {
  later: (callback, delay) => setTimeout(callback, delay),
  clear: (handle) => clearTimeout(handle),
};
const POLL_MS = 500;
const READ_TIMEOUT_MS = 10000;
const MAX_BACKOFF_MS = 8000;

export class ArenaController {
  private facts = new ArenaFacts();
  private snapshot: ArenaSnapshot = {
    status: null,
    live: null,
    game: null,
    connection: "checking",
    busy: false,
    uncertainCreate: false,
    error: "",
  };
  private listeners = new Set<() => void>();
  private pending: AbortController | null = null;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private generation = 0;
  private active = false;
  private failures = 0;
  private uncertain: UncertainWrite | null = null;
  private rejectedNotice = "";
  private createdGame: string | null = null;
  constructor(
    private api: ArenaApi,
    private clock = browserPollClock,
  ) {}
  getSnapshot = (): ArenaSnapshot => this.snapshot;
  get createdGameId(): string | null { return this.createdGame; }
  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };
  private patch(update: Partial<ArenaSnapshot>): void {
    this.snapshot = { ...this.snapshot, ...update };
    this.listeners.forEach((listener) => listener());
  }
  private cancel(): void {
    this.generation++;
    this.pending?.abort();
    this.pending = null;
    if (this.timer !== null) this.clock.clear(this.timer);
    this.timer = null;
  }
  start = (): void => {
    if (this.active) return;
    this.active = true;
    void this.poll(this.generation);
  };
  stop = (): void => {
    this.active = false;
    this.createdGame = null;
    this.cancel();
  };
  reconnect = (): void => {
    if (this.snapshot.busy) return;
    this.cancel();
    this.failures = 0;
    this.patch({ connection: "checking", error: "" });
    if (this.active) void this.poll(this.generation);
  };
  /** Watching another session requires an explicit action, never an implicit jump. */
  watch = (): void => {
    if (this.snapshot.busy) return;
    this.createdGame = null;
    this.cancel();
    this.patch({ game: this.snapshot.status?.active_game_id ?? null, live: null });
    if (this.active) void this.poll(this.generation);
  };
  private current(generation: number): boolean {
    return this.active && generation === this.generation;
  }
  private failure(error: unknown, writing = false): void {
    let message = "无法连接对局服务，正在重试连接";
    if (error instanceof ArenaError) message = error.message;
    if (writing) message += "；操作结果待核对，请勿重复操作";
    let connection: ArenaSnapshot["connection"] = "failed";
    if (error instanceof ArenaError && error.code === 404) connection = "disabled";
    this.patch({ connection, error: message });
  }
  private writeMessage(status: ArenaStatus): string {
    const pending = this.uncertain;
    if (!pending) return this.rejectedNotice;
    const expected = {
      pause: "paused",
      resume: "running",
      stop: "stopped",
      create: "running",
    };
    let confirmed =
      pending.action === "create" &&
      status.active_game_id !== null &&
      status.active_game_id !== pending.game;
    if (pending.action === "reconcile") confirmed = !status.spending_blocked;
    else if (pending.action !== "create")
      confirmed =
        status.active_game_id === pending.game &&
        status.status === expected[pending.action];
    if (confirmed) {
      this.uncertain = null;
      this.patch({ uncertainCreate: false });
    }
    return this.uncertain?.message ?? "";
  }
  private async read(generation: number, signal: AbortSignal): Promise<void> {
    const status = await this.api.status(signal);
    if (!this.current(generation)) return;
    const game = this.snapshot.game ?? status.active_game_id;
    let connection: ArenaSnapshot["connection"] = "disabled";
    if (status.enabled) connection = "ready";
    const error = this.writeMessage(status);
    this.patch({ status, game, connection, error });
    if (!status.enabled || game === null) return;
    const incoming = await this.api.live(game, signal);
    if (!this.current(generation) || game !== this.snapshot.game) return;
    const live = this.facts.accept(incoming, this.snapshot.live);
    this.patch({ live, connection: "ready", error });
  }
  private async poll(generation: number): Promise<void> {
    if (!this.current(generation)) return;
    const pending = new AbortController();
    this.pending = pending;
    const timeout = this.clock.later(() => pending.abort(), READ_TIMEOUT_MS);
    try {
      await this.read(generation, pending.signal);
      this.failures = 0;
    } catch (error: unknown) {
      if (this.current(generation)) {
        this.failures++;
        this.failure(error);
      }
    } finally {
      this.clock.clear(timeout);
      if (this.pending === pending) this.pending = null;
    }
    if (!this.current(generation)) return;
    const delay = Math.min(MAX_BACKOFF_MS, POLL_MS * 2 ** this.failures);
    this.timer = this.clock.later(() => {
      this.timer = null;
      void this.poll(generation);
    }, delay);
  }
  private async write(
    operation: (signal: AbortSignal) => Promise<ArenaStatus>,
    action: WriteAction,
  ): Promise<void> {
    if (!this.active || this.snapshot.busy) return;
    if (action === "create" || action === "stop") this.createdGame = null;
    this.cancel();
    const generation = this.generation;
    const pending = new AbortController();
    const previousGame = this.snapshot.status?.active_game_id ?? null;
    this.pending = pending;
    this.uncertain = null;
    this.rejectedNotice = "";
    this.patch({ busy: true, uncertainCreate: false, error: "" });
    try {
      const status = await writeDeadline(operation, pending, this.clock);
      if (!this.current(generation)) return;
      this.written(status, action);
    } catch (error: unknown) {
      if (this.current(generation)) {
        this.writeFailed(error, action, previousGame);
      }
    } finally {
      if (this.current(generation)) {
        this.pending = null;
        this.patch({ busy: false });
        void this.poll(generation);
      }
    }
  }
  private writeFailed(
    error: unknown,
    action: WriteAction,
    game: string | null,
  ): void {
    const rejected =
      action === "create" &&
      error instanceof ArenaError &&
      error.outcome === "rejected";
    this.failure(error, !rejected);
    if (rejected) {
      this.rejectedNotice = this.snapshot.error;
      return;
    }
    this.uncertain = { action, game, message: this.snapshot.error };
    this.patch({ uncertainCreate: action === "create" });
  }
  private written(status: ArenaStatus, action: WriteAction): void {
    if (action === "create" && status.active_game_id === null)
      throw new ArenaError("新局结果尚未确认，请核对服务");
    const update: Partial<ArenaSnapshot> = { status, connection: "ready" };
    if (action === "create") {
      this.createdGame = status.active_game_id;
      update.game = status.active_game_id;
      update.live = null;
    } else if (action !== "reconcile" && this.snapshot.live)
      update.live = {
        ...this.snapshot.live,
        status: status.status,
        thinking_seat: null,
        error: status.error,
      };
    this.patch(update);
  }
  create = (players: Players, roles?: ShowmatchRoles): Promise<void> =>
    this.write((signal) => this.api.create([...players], signal, roles), "create");
  reconcile = (): Promise<void> =>
    this.write((signal) => this.api.reconcile(signal), "reconcile");
  saveBudget = async (input: BudgetInput, signal: AbortSignal): Promise<ArenaStatus> => {
    if (this.snapshot.busy) throw new Error("当前操作尚未完成，请稍后保存预算");
    this.cancel();
    const generation = this.generation;
    this.patch({ busy: true });
    try {
      const status = await this.api.budget(input, signal);
      if (this.current(generation)) {
        if (!status.budget_limit_enabled) this.rejectedNotice = "";
        this.patch({ status, error: this.writeMessage(status) });
      }
      return status;
    } finally {
      if (this.current(generation)) {
        this.patch({ busy: false }); void this.poll(generation);
      }
    }
  };
  control = (action: Control): Promise<void> => {
    const game = this.snapshot.game;
    if (game === null) return Promise.resolve();
    return this.write((signal) => this.api.control(game, action, signal), action);
  };
}
