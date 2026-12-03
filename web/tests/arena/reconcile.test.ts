/** Conservative reconciliation is an explicit, single, guarded write. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createArenaApi } from "../../src/api/arena/api";
import { ArenaController } from "../../src/arena/session/controller";
import { decodeStatus } from "../../src/arena/session/decode";
import { canStart } from "../../src/controls/arena/SetupControls";
import { deferred, fakeApi, json, live, settled, status } from "./test-support";
import { MIXED, type ArenaStatus } from "../../src/arena/session/types";

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());
const locked = () => status({ spending_blocked: true, reserved_usd: "0.3049152" });
const unlocked = () => status({ spending_blocked: false, spent_usd: "0.3049152" });

describe("reconciliation boundary", () => {
  it.each([undefined, null, 0, 1, "true", "false"])(
    "rejects a missing or non-boolean lock flag: %s", (value) => {
      expect(() => decodeStatus({ ...status(), spending_blocked: value })).toThrow();
    },
  );
  it("preserves the explicit boolean and honest unknown spending", () => {
    expect(decodeStatus(locked())).toMatchObject({
      spending_blocked: true, spent_usd: null, reserved_usd: "0.3049152",
    });
    expect(decodeStatus(unlocked()).spending_blocked).toBe(false);
  });
  it("sends exactly one same-origin empty JSON POST with the CSRF header", async () => {
    const fetcher = vi.fn<typeof fetch>(async () => json(unlocked()));
    const signal = new AbortController().signal;
    expect(await createArenaApi(fetcher).reconcile(signal)).toEqual(unlocked());
    expect(fetcher).toHaveBeenCalledExactlyOnceWith("/api/arena/reconcile", {
      method: "POST", body: "{}", cache: "no-store", redirect: "error",
      credentials: "same-origin", signal,
      headers: { "Content-Type": "application/json", "X-Arena-Request": "1" },
    });
  });
  it.each([409, 503, 500])("never retries failed reconcile HTTP %i", async (code) => {
    const fetcher = vi.fn<typeof fetch>(async () => json({ detail: "private" }, code));
    await expect(createArenaApi(fetcher).reconcile(new AbortController().signal))
      .rejects.toBeDefined();
    expect(fetcher).toHaveBeenCalledTimes(1);
  });
  it("explains unsettled reserves on blocked admission", async () => {
    const api = createArenaApi(vi.fn(async () =>
      json({ detail: "Arena spending unavailable" }, 503)));
    await expect(api.create([...MIXED], new AbortController().signal))
      .rejects.toMatchObject({ outcome: "rejected", message: expect.stringContaining(
        "未结预留，付费模型已自动安全锁定（未超出总预算）",
      ) });
  });
});

describe("reconciliation controller", () => {
  it("blocks paid admission while allowing local bots", () => {
    const snapshot = new ArenaController(fakeApi()).getSnapshot();
    const ready = { ...snapshot, connection: "ready" as const, status: locked() };
    expect(canStart(ready, [...MIXED])).toBe(false);
    expect(canStart(ready, ["greedy_bot", "random_bot", "greedy_bot"])).toBe(true);
  });
  it("serializes clicks and preserves returned accounting", async () => {
    const api = fakeApi(locked());
    const pending = deferred<ArenaStatus>();
    vi.mocked(api.reconcile).mockReturnValue(pending.promise);
    const controller = new ArenaController(api);
    controller.start();
    await settled();
    const first = controller.reconcile();
    await settled();
    await controller.reconcile();
    expect(api.reconcile).toHaveBeenCalledTimes(1);
    expect(controller.getSnapshot().busy).toBe(true);
    vi.mocked(api.status).mockResolvedValue(unlocked());
    pending.resolve(unlocked());
    await first;
    expect(controller.getSnapshot().status).toEqual(unlocked());
    expect(canStart(controller.getSnapshot(), [...MIXED])).toBe(true);
    expect(api.create).not.toHaveBeenCalled();
    controller.stop();
  });
  it("polls uncertain reconciliation and confirms an unlocked GET", async () => {
    const api = fakeApi(locked());
    vi.mocked(api.reconcile).mockRejectedValue(new TypeError("lost response"));
    const controller = new ArenaController(api);
    controller.start();
    await settled();
    await controller.reconcile();
    await vi.advanceTimersByTimeAsync(2000);
    expect(controller.getSnapshot().error).toContain("操作结果待核对");
    expect(controller.getSnapshot().status?.spending_blocked).toBe(true);
    expect(api.reconcile).toHaveBeenCalledTimes(1);
    vi.mocked(api.status).mockResolvedValue(unlocked());
    await vi.advanceTimersByTimeAsync(500);
    expect(controller.getSnapshot().error).toBe("");
    expect(api.reconcile).toHaveBeenCalledTimes(1);
    expect(api.create).not.toHaveBeenCalled();
    controller.stop();
  });
  it("ignores late success and keeps the stopped picture", async () => {
    const current = status({ ...locked(), active_game_id: live().game_id,
      status: "stopped" });
    const api = fakeApi(current);
    vi.mocked(api.live).mockResolvedValue(live("3", { status: "stopped" }));
    const pending = deferred<ArenaStatus>();
    vi.mocked(api.reconcile).mockReturnValue(pending.promise);
    const controller = new ArenaController(api);
    controller.start();
    await settled();
    const picture = controller.getSnapshot().live?.timeline;
    const writing = controller.reconcile();
    await vi.advanceTimersByTimeAsync(10000);
    await writing;
    pending.resolve(unlocked());
    await settled();
    await vi.advanceTimersByTimeAsync(2000);
    expect(controller.getSnapshot().status).toEqual(current);
    expect(controller.getSnapshot().live?.timeline).toBe(picture);
    expect(controller.getSnapshot().error).toContain("结果不确定");
    expect(api.reconcile).toHaveBeenCalledTimes(1);
    controller.stop();
  });
});
