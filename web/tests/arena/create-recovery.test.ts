/** Real transport classifications feed admission without automatic POST retries. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createArenaApi } from "../../src/api/arena/api";
import { ArenaController } from "../../src/arena/session/controller";
import { canStart } from "../../src/controls/arena/SetupControls";
import { deferred, json, live, settled, status } from "./test-support";
import { MIXED, type ArenaStatus, type Players } from "../../src/arena/session/types";

const local: Players = ["greedy_bot", "random_bot", "greedy_bot"];
const refusal = { detail: "Arena spending unavailable" };
function transport(initial: ArenaStatus) {
  let current = initial;
  const fetcher = vi.fn<typeof fetch>(async (input, init) => {
    if (init?.method === "POST") return json(refusal, 503);
    if (String(input).endsWith("/live"))
      return json(live("3", { status: "stopped", thinking_seat: null }));
    return json(current);
  });
  return { fetcher, update: (next: ArenaStatus) => { current = next; } };
}
function posts(fetcher: ReturnType<typeof transport>["fetcher"]): number {
  return fetcher.mock.calls.filter((call) => call[1]?.method === "POST").length;
}
beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());
describe("confirmed versus uncertain creation", () => {
  it.each(["idle", "stopped"] as const)(
    "admits explicit local creation after confirmed refusal from %s",
    async (phase) => {
      let game: string | null = null;
      if (phase === "stopped") game = live().game_id;
      const fake = transport(status({
        active_game_id: game, status: phase, cost_usd: null,
        spent_usd: null, reserved_usd: "0.3024576",
      }));
      const controller = new ArenaController(createArenaApi(fake.fetcher));
      controller.start();
      await vi.advanceTimersByTimeAsync(0);
      await controller.create([...MIXED]);
      controller.reconnect();
      await vi.advanceTimersByTimeAsync(1500);
      expect(controller.getSnapshot().uncertainCreate).toBe(false);
      expect(controller.getSnapshot().error).toContain("未结预留");
      expect(canStart(controller.getSnapshot(), local)).toBe(true);
      expect(posts(fake.fetcher)).toBe(1);
      const accepted = status({ active_game_id: live().game_id, status: "running" });
      fake.update(accepted);
      fake.fetcher.mockResolvedValueOnce(json(accepted, 201));
      await controller.create(local);
      expect(posts(fake.fetcher)).toBe(2);
      expect(controller.getSnapshot().status?.status).toBe("running");
      expect(controller.getSnapshot().error).toBe("");
      expect(controller.getSnapshot().uncertainCreate).toBe(false);
      controller.stop();
    },
  );
  it.each(["idle", "stopped"] as const)(
    "keeps generic 503 locked after %s GET reconciliation",
    async (phase) => {
      let game: string | null = null;
      if (phase === "stopped") game = live().game_id;
      const fake = transport(status({ active_game_id: game, status: phase }));
      const controller = new ArenaController(createArenaApi(fake.fetcher));
      controller.start();
      await vi.advanceTimersByTimeAsync(0);
      fake.fetcher.mockResolvedValueOnce(json({ detail: "Resource unavailable" }, 503));
      await controller.create([...MIXED]);
      controller.reconnect();
      await vi.advanceTimersByTimeAsync(1500);
      expect(controller.getSnapshot().uncertainCreate).toBe(true);
      expect(canStart(controller.getSnapshot(), local)).toBe(false);
      expect(posts(fake.fetcher)).toBe(1);
      controller.stop();
    },
  );
  it("ignores a definitive refusal arriving after the uncertain timeout", async () => {
    const fake = transport(status());
    const controller = new ArenaController(createArenaApi(fake.fetcher));
    controller.start();
    await vi.advanceTimersByTimeAsync(0);
    const late = deferred<Response>();
    fake.fetcher.mockReturnValueOnce(late.promise);
    const writing = controller.create([...MIXED]);
    await vi.advanceTimersByTimeAsync(10000);
    await writing;
    expect(controller.getSnapshot().uncertainCreate).toBe(true);
    late.resolve(json(refusal, 503));
    await settled();
    controller.reconnect();
    await vi.advanceTimersByTimeAsync(1500);
    expect(controller.getSnapshot().uncertainCreate).toBe(true);
    expect(canStart(controller.getSnapshot(), local)).toBe(false);
    expect(posts(fake.fetcher)).toBe(1);
    controller.stop();
  });
});
