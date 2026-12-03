/** Test-only service doubles and checked-in public show output; never a live source. */
import { vi } from "vitest";
import prefixes from "../director/fixtures/public-prefixes.json";
import { refereeView } from "../../src/shared/contract-samples";
import type { Timeline } from "../../src/shared/types";
import { evaluate } from "../../src/timeline/evaluate";
import { MIXED, type ArenaApi, type ArenaLive, type ArenaStatus } from "../../src/arena/session/types";

export function timeline(prefix = "3"): Timeline {
  const source = prefixes as unknown as Record<string, Timeline>;
  const value = source[prefix];
  if (!value) throw new Error(`Unknown test prefix ${prefix}`);
  return structuredClone(value);
}
export function status(update: Partial<ArenaStatus> = {}): ArenaStatus {
  return {
    enabled: true,
    deepseek_configured: true,
    model_id: "service-model-id",
    active_game_id: null,
    status: "idle",
    players: [...MIXED],
    calls: 0,
    cost_usd: null,
    reserved_usd: "0.00",
    game_cap_usd: "0.50",
    total_cap_usd: "2.00",
    spent_usd: null,
    spending_blocked: false,
    budget_limit_enabled: true,
    error: null,
    ...update,
  };
}
export function live(prefix = "3", update: Partial<ArenaLive> = {}): ArenaLive {
  const value = timeline(prefix);
  const overlay = evaluate(value, value.duration_ms).overlay;
  return {
    game_id: value.game_id,
    seq: Number(prefix) - 1,
    timeline: value,
    state: {
      ...structuredClone(refereeView),
      game_id: value.game_id,
      turn_id: overlay.turn_id,
      history: [],
    },
    status: "running",
    calls: 1,
    cost_usd: null,
    error: null,
    thinking_seat: overlay.seat,
    ...update,
  };
}
export function fakeApi(initial = status()): ArenaApi {
  let current = initial;
  return {
    status: vi.fn(async () => current),
    budget: vi.fn(async (input) => { current = { ...current, ...input }; return current; }),
    live: vi.fn(async () => live()),
    create: vi.fn(async () => {
      current = status({ active_game_id: "t30_bot_public", status: "running" });
      return current;
    }),
    control: vi.fn(async () => {
      current = status({ active_game_id: "t30_bot_public", status: "paused" });
      return current;
    }),
    reconcile: vi.fn(async () => {
      current = { ...current, spending_blocked: false, reserved_usd: "0" };
      return current;
    }),
  };
}
export function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}
export async function settled(): Promise<void> {
  await Promise.resolve();
  await Promise.resolve();
  await Promise.resolve();
  await Promise.resolve();
  await Promise.resolve();
  await Promise.resolve();
}
export function json(value: unknown, code = 200): Response {
  return new Response(JSON.stringify(value), {
    status: code,
    headers: { "Content-Type": "application/json" },
  });
}
