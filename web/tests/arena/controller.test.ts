/** Polling races use injected API promises and virtual timers, without real network. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ArenaController } from "../../src/arena/session/controller";
import { deferred, fakeApi, live, settled, status } from "./test-support";
import { MIXED, type ArenaLive, type ArenaStatus } from "../../src/arena/session/types";

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());
function running() {
  return status({ active_game_id: "t30_bot_public", status: "running" });
}

describe("sequential Arena polling", () => {
  it("refreshes same-seq metering and new-seq same-rev facts every 500ms", async () => {
    const api = fakeApi(running());
    const read = vi.mocked(api.live);
    read
      .mockResolvedValueOnce(live())
      .mockResolvedValueOnce(live("3", { calls: 3, cost_usd: "0.02" }))
      .mockResolvedValueOnce(live("5"));
    const controller = new ArenaController(api);
    controller.start();
    await settled();
    const timeline = controller.getSnapshot().live?.timeline;
    await vi.advanceTimersByTimeAsync(500);
    expect(controller.getSnapshot().live?.timeline).toBe(timeline);
    expect(controller.getSnapshot().live?.calls).toBe(3);
    await vi.advanceTimersByTimeAsync(500);
    expect(controller.getSnapshot().live?.seq).toBe(4);
    expect(read).toHaveBeenCalledTimes(3);
    controller.stop();
  });
  it("does not overlap requests and aborts an unfinished read on unmount", async () => {
    const api = fakeApi();
    const pending = deferred<ArenaStatus>();
    vi.mocked(api.status).mockReturnValueOnce(pending.promise);
    const controller = new ArenaController(api);
    controller.start();
    await vi.advanceTimersByTimeAsync(3000);
    expect(api.status).toHaveBeenCalledTimes(1);
    const signal = vi.mocked(api.status).mock.calls[0]![0];
    controller.stop();
    expect(signal.aborted).toBe(true);
    pending.resolve(running());
    await settled();
    expect(api.live).not.toHaveBeenCalled();
    expect(controller.getSnapshot().status).toBeNull();
    expect(vi.getTimerCount()).toBe(0);
  });
  it("rejects stale completions after creating a new game", async () => {
    const api = fakeApi(running());
    const pending = deferred<ArenaLive>();
    vi.mocked(api.live).mockReturnValueOnce(pending.promise);
    const controller = new ArenaController(api);
    controller.start();
    await settled();
    const signal = vi.mocked(api.live).mock.calls[0]![1];
    vi.mocked(api.create).mockResolvedValue(
      status({ active_game_id: "new_game", status: "running" }),
    );
    vi.mocked(api.status).mockResolvedValue(
      status({ active_game_id: "new_game", status: "running" }),
    );
    const next = live();
    next.game_id = "new_game";
    next.state.game_id = "new_game";
    next.timeline!.game_id = "new_game";
    vi.mocked(api.live).mockResolvedValue(next);
    await controller.create([...MIXED]);
    await settled();
    pending.resolve(live("5"));
    await settled();
    expect(signal.aborted).toBe(true);
    expect(controller.getSnapshot().game).toBe("new_game");
    expect(controller.getSnapshot().live?.game_id).toBe("new_game");
    controller.stop();
  });
  it("never automatically changes an already selected game", async () => {
    const api = fakeApi(running());
    const controller = new ArenaController(api);
    controller.start();
    await settled();
    vi.mocked(api.status).mockResolvedValue(
      status({ active_game_id: "other_game", status: "running" }),
    );
    await vi.advanceTimersByTimeAsync(500);
    expect(controller.getSnapshot().game).toBe("t30_bot_public");
    expect(vi.mocked(api.live).mock.lastCall?.[0]).toBe("t30_bot_public");
    controller.watch();
    await settled();
    expect(controller.getSnapshot().game).toBe("other_game");
    controller.stop();
  });
  it("backs off read failures and preserves the last valid picture", async () => {
    const api = fakeApi(running());
    const controller = new ArenaController(api);
    controller.start();
    await settled();
    const before = controller.getSnapshot().live;
    vi.mocked(api.live).mockRejectedValue(new Error("offline"));
    await vi.advanceTimersByTimeAsync(500);
    expect(controller.getSnapshot()).toMatchObject({
      connection: "failed",
      live: before,
    });
    const count = vi.mocked(api.status).mock.calls.length;
    await vi.advanceTimersByTimeAsync(999);
    expect(api.status).toHaveBeenCalledTimes(count);
    await vi.advanceTimersByTimeAsync(1);
    expect(api.status).toHaveBeenCalledTimes(count + 1);
    controller.stop();
  });
  it("checks uncertain writes without retrying or auto-starting", async () => {
    const api = fakeApi();
    const controller = new ArenaController(api);
    controller.start();
    await settled();
    vi.mocked(api.create).mockRejectedValue(new Error("request outcome unknown"));
    await controller.create([...MIXED]);
    await settled();
    await vi.advanceTimersByTimeAsync(2000);
    expect(api.create).toHaveBeenCalledTimes(1);
    expect(api.status).toHaveBeenCalled();
    controller.stop();
  });
  it.each(["paused", "stopped", "finished", "error"] as const)(
    "keeps %s truthful and never starts another game",
    async (gameStatus) => {
      const api = fakeApi(running());
      let error = null;
      if (gameStatus === "error") error = "失败";
      vi.mocked(api.live).mockResolvedValue(
        live("5", {
          status: gameStatus,
          thinking_seat: null,
          error,
        }),
      );
      const controller = new ArenaController(api);
      controller.start();
      await settled();
      await vi.advanceTimersByTimeAsync(1000);
      expect(controller.getSnapshot().live?.status).toBe(gameStatus);
      expect(api.create).not.toHaveBeenCalled();
      controller.stop();
    },
  );
  it("stops through the API and keeps the suspended show", async () => {
    const api = fakeApi(running());
    const controller = new ArenaController(api);
    controller.start();
    await settled();
    vi.mocked(api.control).mockResolvedValue(
      status({ active_game_id: "t30_bot_public", status: "stopped" }),
    );
    vi.mocked(api.live).mockResolvedValue(
      live("3", { status: "stopped", thinking_seat: null }),
    );
    await controller.control("stop");
    await settled();
    expect(api.control).toHaveBeenCalledWith(
      "t30_bot_public",
      "stop",
      expect.any(AbortSignal),
    );
    expect(controller.getSnapshot().live?.status).toBe("stopped");
    expect(controller.getSnapshot().live?.timeline).not.toBeNull();
    controller.stop();
  });
});
