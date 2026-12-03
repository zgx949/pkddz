/** A missing POST response must not suspend service reconciliation forever. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ArenaController } from "../../src/arena/session/controller";
import { deferred, fakeApi, settled, status } from "./test-support";
import { MIXED, type ArenaStatus } from "../../src/arena/session/types";

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());
describe("uncertain write deadline", () => {
  it("aborts hanging writes and resumes GET without another POST", async () => {
    const api = fakeApi();
    const pending = deferred<ArenaStatus>();
    vi.mocked(api.create).mockReturnValue(pending.promise);
    const controller = new ArenaController(api);
    controller.start();
    await settled();
    const write = controller.create([...MIXED]);
    await settled();
    await vi.advanceTimersByTimeAsync(9999);
    expect(controller.getSnapshot().busy).toBe(true);
    await vi.advanceTimersByTimeAsync(1);
    await write;
    expect(controller.getSnapshot().busy).toBe(false);
    expect(controller.getSnapshot().error).toContain("结果不确定");
    expect(controller.getSnapshot().uncertainCreate).toBe(true);
    expect(vi.mocked(api.create).mock.calls[0]![1].aborted).toBe(true);
    await vi.advanceTimersByTimeAsync(110000);
    expect(api.create).toHaveBeenCalledTimes(1);
    expect(vi.mocked(api.status).mock.calls.length).toBeGreaterThan(1);
    controller.stop();
  });
  it("rejects late success after GET selects a different game", async () => {
    const api = fakeApi();
    const pending = deferred<ArenaStatus>();
    vi.mocked(api.create).mockReturnValue(pending.promise);
    const controller = new ArenaController(api);
    controller.start();
    await settled();
    void controller.create([...MIXED]);
    await settled();
    vi.mocked(api.status).mockResolvedValue(
      status({ active_game_id: "confirmed_game", status: "running" }),
    );
    await vi.advanceTimersByTimeAsync(10000);
    expect(controller.getSnapshot().game).toBe("confirmed_game");
    expect(controller.getSnapshot().uncertainCreate).toBe(false);
    pending.resolve(status({ active_game_id: "late_old_game", status: "running" }));
    await settled();
    expect(controller.getSnapshot().game).toBe("confirmed_game");
    expect(api.create).toHaveBeenCalledTimes(1);
    controller.stop();
  });
  it("cancels the deadline and late updates after unmount", async () => {
    const api = fakeApi();
    const pending = deferred<ArenaStatus>();
    vi.mocked(api.create).mockReturnValue(pending.promise);
    const controller = new ArenaController(api);
    controller.start();
    await settled();
    const write = controller.create([...MIXED]);
    await settled();
    controller.stop();
    await write;
    expect(vi.getTimerCount()).toBe(0);
    const before = controller.getSnapshot();
    pending.resolve(status());
    await settled();
    expect(controller.getSnapshot()).toBe(before);
  });
});
