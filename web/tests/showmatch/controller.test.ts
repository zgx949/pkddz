import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ShowmatchController } from "../../src/showmatch/session/controller";
import { ShowmatchError } from "../../src/showmatch/session/decode";
import { api, deferred, live, receipt, settled } from "./test-support";
beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());
it("polls serially and reads configuration without writes", async () => {
  const service = api();
  const controller = new ShowmatchController(service);
  controller.start(); await settled();
  expect(controller.getSnapshot().connection).toBe("ready");
  expect(service.config).toHaveBeenCalledOnce();
  expect(service.create).not.toHaveBeenCalled();
  expect(service.control).not.toHaveBeenCalled();
  controller.stop(); await vi.advanceTimersByTimeAsync(1000);
  expect(service.status).toHaveBeenCalledOnce();
});
it("makes one write for duplicate clicks", async () => {
  const service = api();
  const pending = deferred<ReturnType<typeof receipt>>();
  vi.mocked(service.create).mockReturnValue(pending.promise);
  const controller = new ShowmatchController(service);
  controller.start(); await settled();
  const input = { mode_id: "happy-call-rob/v1" } as const;
  const writing = controller.create(input);
  void controller.create(input);
  expect(service.create).toHaveBeenCalledOnce();
  pending.resolve(receipt()); await writing; await settled();
  expect(controller.createdGameId).toBe(receipt().game_id);
  controller.stop();
});
it("locks unknown creation until a read confirms a new active ID", async () => {
  const service = api();
  vi.mocked(service.create).mockRejectedValue(new Error("offline"));
  const controller = new ShowmatchController(service);
  controller.start(); await settled();
  await controller.create({ mode_id: "happy-call-rob/v1" }); await settled();
  expect(controller.getSnapshot().uncertain).toBe(true);
  await controller.create({ mode_id: "happy-call-rob/v1" });
  expect(service.create).toHaveBeenCalledOnce();
  vi.mocked(service.status).mockResolvedValue({ enabled: true, active: receipt() });
  await vi.advanceTimersByTimeAsync(500); await settled();
  expect(controller.getSnapshot().uncertain).toBe(false);
  controller.stop();
});
it("does not label 503 initialization failure as a rejected create", async () => {
  const service = api();
  vi.mocked(service.create).mockRejectedValue(new ShowmatchError("init failed", 503));
  const controller = new ShowmatchController(service);
  controller.start(); await settled();
  await controller.create({ mode_id: "happy-call-rob/v1" }); await settled();
  expect(controller.getSnapshot().uncertain).toBe(true);
  controller.stop();
});
it("ignores a late status read after stop", async () => {
  const service = api();
  const pending = deferred<Awaited<ReturnType<typeof service.status>>>();
  vi.mocked(service.status).mockReturnValue(pending.promise);
  const controller = new ShowmatchController(service);
  controller.start(); controller.stop();
  pending.resolve({ enabled: true, active: receipt() }); await settled();
  expect(controller.getSnapshot().service).toBeNull();
  expect(service.live).not.toHaveBeenCalled();
});
it.each(["running", "paused", "error"] as const)(
  "unlocks a known control retry after confirming the same game is %s", async (phase) => {
    const service = api();
    vi.mocked(service.status).mockResolvedValue({ enabled: true, active: receipt({ status: phase }) });
    vi.mocked(service.live).mockResolvedValue(live({ status: phase }));
    vi.mocked(service.control).mockRejectedValueOnce(new ShowmatchError("stop pending", 503));
    const controller = new ShowmatchController(service);
    controller.start(); await settled();
    await controller.control("stop"); await settled();
    expect(controller.getSnapshot().connection).toBe("ready");
    expect(controller.getSnapshot().uncertain).toBe(false);
    await controller.control("stop");
    expect(service.control).toHaveBeenCalledTimes(2);
    expect(service.create).not.toHaveBeenCalled();
    controller.stop();
  },
);
