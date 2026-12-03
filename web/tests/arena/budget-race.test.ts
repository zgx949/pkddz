import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ArenaController } from "../../src/arena/session/controller";
import { ShowmatchController } from "../../src/showmatch/session/controller";
import { api as showmatchApi } from "../showmatch/test-support";
import { deferred, fakeApi, settled, status } from "./test-support";
beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());
const CAPS = { game_cap_usd: "10", total_cap_usd: "100", budget_limit_enabled: false };
it("cancels the old classic GET before saving and ignores its late old caps", async () => {
  const api = fakeApi();
  const pending = deferred<ReturnType<typeof status>>();
  vi.mocked(api.status).mockResolvedValue(status(CAPS))
    .mockResolvedValueOnce(status()).mockReturnValueOnce(pending.promise);
  vi.mocked(api.budget).mockResolvedValue(status(CAPS));
  const controller = new ArenaController(api);
  controller.start(); await settled();
  await vi.advanceTimersByTimeAsync(500);
  const signal = vi.mocked(api.status).mock.calls[1]![0];
  await controller.saveBudget(CAPS, new AbortController().signal);
  expect(signal.aborted).toBe(true);
  expect(controller.getSnapshot().status?.game_cap_usd).toBe("10");
  pending.resolve(status()); await settled();
  expect(controller.getSnapshot().status?.game_cap_usd).toBe("10");
  expect(controller.getSnapshot().status?.total_cap_usd).toBe("100");
  expect(controller.getSnapshot().status?.budget_limit_enabled).toBe(false);
  controller.stop();
});
it("cancels the old Showmatch config GET before saving and ignores its late caps", async () => {
  const api = showmatchApi();
  const pending = deferred<ReturnType<typeof status>>();
  vi.mocked(api.config).mockResolvedValue(status(CAPS))
    .mockResolvedValueOnce(status()).mockReturnValueOnce(pending.promise);
  vi.mocked(api.budget).mockResolvedValue(status(CAPS));
  const controller = new ShowmatchController(api);
  controller.start(); await settled();
  await vi.advanceTimersByTimeAsync(500);
  const signal = vi.mocked(api.config).mock.calls[1]![0];
  await controller.saveBudget(CAPS, new AbortController().signal);
  expect(signal.aborted).toBe(true);
  expect(controller.getSnapshot().config?.game_cap_usd).toBe("10");
  pending.resolve(status()); await settled();
  expect(controller.getSnapshot().config?.game_cap_usd).toBe("10");
  expect(controller.getSnapshot().config?.total_cap_usd).toBe("100");
  expect(controller.getSnapshot().config?.budget_limit_enabled).toBe(false);
  controller.stop();
});
