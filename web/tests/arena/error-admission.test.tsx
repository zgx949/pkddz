/** An admitted error game remains controllable until its stop is acknowledged. */
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ArenaPage } from "../../src/pages/ArenaPage";
import { deferred, fakeApi, live, settled, status } from "./test-support";
import type { ArenaStatus } from "../../src/arena/session/types";
vi.mock("../../src/stage/render/SceneBackground", () => ({ SceneBackground: () => null }));
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});
describe("error session admission", () => {
  it("keeps error admission until the backend acknowledges stop", async () => {
    window.history.replaceState(null, "", "/");
    const game = "t30_bot_public";
    const api = fakeApi(
      status({ active_game_id: game, status: "error", error: "execution failed" }),
    );
    vi.mocked(api.live).mockResolvedValue(
      live("3", { status: "error", thinking_seat: null }),
    );
    const pending = deferred<ArenaStatus>();
    vi.mocked(api.control).mockReturnValue(pending.promise);
    render(<ArenaPage api={api} />);
    await act(settled);
    expect(screen.getByRole("button", { name: /开始新一局/ })).toHaveProperty(
      "disabled",
      true,
    );
    expect(screen.getByRole("button", { name: "停止本局" })).toHaveProperty(
      "disabled",
      false,
    );
    fireEvent.click(screen.getByRole("button", { name: "停止本局" }));
    await act(settled);
    expect(screen.queryByText("已手动停止")).toBeNull();
    vi.mocked(api.status).mockResolvedValue(
      status({ active_game_id: game, status: "stopped" }),
    );
    vi.mocked(api.live).mockResolvedValue(
      live("3", { status: "stopped", thinking_seat: null }),
    );
    await act(async () => {
      pending.resolve(status({ active_game_id: game, status: "stopped" }));
      await settled();
    });
    expect(screen.getByText("已手动停止")).toBeDefined();
    expect(screen.getByRole("button", { name: /开始新一局/ })).toHaveProperty(
      "disabled",
      false,
    );
    expect(api.create).not.toHaveBeenCalled();
  });
  it("restores real controls and reconnect after a timed-out pause", async () => {
    vi.useFakeTimers();
    window.history.replaceState(null, "", "/");
    const api = fakeApi(
      status({ active_game_id: "t30_bot_public", status: "running" }),
    );
    vi.mocked(api.control).mockReturnValue(deferred<ArenaStatus>().promise);
    render(<ArenaPage api={api} />);
    await act(settled);
    fireEvent.click(screen.getByRole("button", { name: "暂停对局" }));
    await act(() => vi.advanceTimersByTimeAsync(10000));
    expect(screen.getByRole("alert").textContent).toContain("结果不确定");
    expect(screen.getByRole("button", { name: "停止本局" })).toHaveProperty(
      "disabled",
      false,
    );
    expect(screen.getByRole("button", { name: "暂停对局" })).toHaveProperty(
      "disabled",
      false,
    );
    expect(api.control).toHaveBeenCalledTimes(1);
  });
  it("checks uncertain creation without another POST", async () => {
    vi.useFakeTimers();
    window.history.replaceState(null, "", "/");
    const api = fakeApi();
    vi.mocked(api.create).mockReturnValue(deferred<ArenaStatus>().promise);
    render(<ArenaPage api={api} />);
    await act(settled);
    fireEvent.click(screen.getByRole("button", { name: /开始新一局/ }));
    await act(() => vi.advanceTimersByTimeAsync(10000));
    const reads = vi.mocked(api.status).mock.calls.length;
    const check = screen.getByRole("button", { name: "核对操作结果" });
    expect(check).toHaveProperty("disabled", false);
    fireEvent.click(check);
    await act(settled);
    expect(vi.mocked(api.status).mock.calls.length).toBeGreaterThan(reads);
    expect(api.create).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: /开始新一局/ })).toHaveProperty(
      "disabled",
      true,
    );
  });
});
