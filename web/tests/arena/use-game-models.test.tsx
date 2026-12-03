import { act, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useGameModels } from "../../src/audit/inspection/use-game-models";
import { InspectionError } from "../../src/audit/inspection/inspection-api";
import { offlineInspection } from "./inspection-test-support";
import { settled } from "./test-support";
afterEach(() => vi.useRealTimers());
it("reads actual physical-seat models incrementally and clears stale models on game changes", async () => {
  vi.useFakeTimers(); const api = offlineInspection(); api.calls = vi.fn(api.calls);
  const hook = renderHook(({ game }) => useGameModels(game, true, api), { initialProps: { game: "current" } });
  await act(settled);
  expect(hook.result.current).toEqual({ 0: "deepseek-flash", 1: "claude-haiku-5-5", 2: "gemini-3.1-flash-lite-preview" });
  await act(() => vi.advanceTimersByTimeAsync(2000));
  expect(api.calls).toHaveBeenLastCalledWith("current", 3, expect.any(AbortSignal));
  vi.mocked(api.calls).mockResolvedValue({ items: [], next_after_id: 0, has_more: false });
  hook.rerender({ game: "different" }); await act(settled);
  expect(hook.result.current).toEqual({}); hook.unmount();
});
it("keeps older servers usable and stops querying unsupported logs", async () => {
  vi.useFakeTimers(); const api = offlineInspection();
  api.calls = vi.fn().mockRejectedValue(new InspectionError("旧服务", 404));
  const hook = renderHook(() => useGameModels("current", true, api)); await act(settled);
  await act(() => vi.advanceTimersByTimeAsync(6000));
  expect(api.calls).toHaveBeenCalledOnce(); expect(hook.result.current).toEqual({}); hook.unmount();
});
