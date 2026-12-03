/** Only generation-current successful create responses issue the new-game signal. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ArenaController } from "../../src/arena/session/controller";
import { ArenaError } from "../../src/arena/session/decode";
import { createApi, gameStatus } from "./new-game.test-support";
import { deferred, settled, status } from "./test-support";
import { MIXED, type ArenaStatus } from "../../src/arena/session/types";

beforeEach(() => vi.useFakeTimers());
afterEach(() => {
  expect(vi.getTimerCount()).toBe(0);
  vi.useRealTimers();
});
describe("confirmed createdGameId getter", () => {
  it("publishes the getter before the unchanged snapshot", async () => {
    const api = createApi();
    const controller = new ArenaController(api);
    const signals: (string | null)[] = [];
    const keys = Object.keys(controller.getSnapshot()).sort();
    controller.subscribe(() => {
      if (controller.getSnapshot().status?.active_game_id === "t30_bot_public")
        signals.push(controller.createdGameId);
    });
    controller.start();
    await settled();
    expect(controller.createdGameId).toBeNull();
    await controller.create([...MIXED]);
    await settled();
    expect(controller.createdGameId).toBe("t30_bot_public");
    expect(signals.length).toBeGreaterThan(0);
    expect(signals.every((value) => value === "t30_bot_public")).toBe(true);
    expect(Object.keys(controller.getSnapshot()).sort()).toEqual(keys);
    controller.stop();
    expect(controller.createdGameId).toBeNull();
  });
  it("never marks a game discovered by ordinary GET or explicit watch", async () => {
    const api = createApi();
    vi.mocked(api.status).mockResolvedValue(gameStatus("old"));
    const controller = new ArenaController(api);
    controller.start();
    await settled();
    expect(controller.getSnapshot().game).toBe("old");
    expect(controller.createdGameId).toBeNull();
    vi.mocked(api.status).mockResolvedValue(gameStatus("observed"));
    await vi.advanceTimersByTimeAsync(500);
    controller.watch();
    await settled();
    expect(controller.getSnapshot().game).toBe("observed");
    expect(controller.createdGameId).toBeNull();
    controller.stop();
  });
  it("clears a prior mark on a new attempt and ignores busy duplicates", async () => {
    const api = createApi();
    const controller = new ArenaController(api);
    controller.start();
    await settled();
    await controller.create([...MIXED]);
    expect(controller.createdGameId).toBe("t30_bot_public");
    const pending = deferred<ArenaStatus>();
    vi.mocked(api.create).mockReturnValue(pending.promise);
    const writing = controller.create([...MIXED]);
    expect(controller.createdGameId).toBeNull();
    await controller.create([...MIXED]);
    await settled();
    expect(api.create).toHaveBeenCalledTimes(2);
    pending.resolve(gameStatus("new"));
    await writing;
    expect(controller.createdGameId).toBe("new");
    controller.stop();
  });
  it.each(["watch", "stop", "control-stop"])(
    "%s clears an existing mark",
    async (action) => {
      const api = createApi();
      const controller = new ArenaController(api);
      controller.start();
      await settled();
      await controller.create([...MIXED]);
      expect(controller.createdGameId).toBe("t30_bot_public");
      if (action === "watch") controller.watch();
      if (action === "stop") controller.stop();
      if (action === "control-stop") await controller.control("stop");
      expect(controller.createdGameId).toBeNull();
      controller.stop();
    },
  );
  it.each(["rejected", "unknown", "null-id"])(
    "does not mark %s creation",
    async (kind) => {
      const api = createApi();
      const controller = new ArenaController(api);
      controller.start();
      await settled();
      if (kind === "rejected")
        vi.mocked(api.create).mockRejectedValue(
          new ArenaError("费用限制拒绝", 503, "rejected"),
        );
      if (kind === "unknown")
        vi.mocked(api.create).mockRejectedValue(new Error("unknown"));
      if (kind === "null-id") vi.mocked(api.create).mockResolvedValue(status());
      await controller.create([...MIXED]);
      await vi.advanceTimersByTimeAsync(1000);
      expect(controller.createdGameId).toBeNull();
      expect(api.create).toHaveBeenCalledOnce();
      controller.stop();
    },
  );
  it("does not infer success when GET reconciles an unknown POST", async () => {
    const api = createApi();
    const controller = new ArenaController(api);
    const late = deferred<ArenaStatus>();
    vi.mocked(api.create).mockReturnValue(late.promise);
    controller.start();
    await settled();
    const writing = controller.create([...MIXED]);
    await vi.advanceTimersByTimeAsync(10000);
    await writing;
    expect(controller.getSnapshot().uncertainCreate).toBe(true);
    vi.mocked(api.status).mockResolvedValue(gameStatus("observed"));
    controller.reconnect();
    await settled();
    expect(controller.getSnapshot().uncertainCreate).toBe(false);
    expect(controller.createdGameId).toBeNull();
    late.resolve(gameStatus("observed"));
    await settled();
    expect(controller.createdGameId).toBeNull();
    expect(api.create).toHaveBeenCalledOnce();
    controller.stop();
  });
  it("ignores a stopped generation's late 201 after restarting reads", async () => {
    const api = createApi();
    const controller = new ArenaController(api);
    const late = deferred<ArenaStatus>();
    vi.mocked(api.create).mockReturnValue(late.promise);
    controller.start();
    await settled();
    const writing = controller.create([...MIXED]);
    await settled();
    controller.stop();
    vi.mocked(api.status).mockResolvedValue(gameStatus("late"));
    controller.start();
    late.resolve(gameStatus("late"));
    await writing;
    await settled();
    expect(controller.createdGameId).toBeNull();
    controller.stop();
  });
  it("never sends or marks an inactive create", async () => {
    const api = createApi();
    const controller = new ArenaController(api);
    await controller.create([...MIXED]);
    expect(api.create).not.toHaveBeenCalled();
    expect(controller.createdGameId).toBeNull();
    controller.stop();
  });
});
