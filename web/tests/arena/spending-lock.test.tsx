/** The lock explains unknown reserves and offers explicit conservative consent. */
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ArenaController } from "../../src/arena/session/controller";
import { SessionInfo } from "../../src/controls/arena/SessionInfo";
import { SetupControls } from "../../src/controls/arena/SetupControls";
import { SpendingLock } from "../../src/controls/arena/SpendingLock";
import { deferred, fakeApi, settled, status } from "./test-support";
import { MIXED, type ArenaStatus, type GameStatus } from "../../src/arena/session/types";

afterEach(cleanup);
function fixture(phase: GameStatus = "idle") {
  const value = status({ spending_blocked: true, reserved_usd: "0.3049152",
    total_cap_usd: "2.00", status: phase });
  const controller = new ArenaController(fakeApi(value));
  const snapshot = { ...controller.getSnapshot(), status: value,
    connection: "ready" as const };
  return { controller, snapshot };
}
describe("visible spending safety lock", () => {
  it("explains the lock, worst-case charge, preserved cap and local fallback", () => {
    const { controller, snapshot } = fixture();
    render(<SessionInfo snapshot={snapshot} controller={controller} state={null} />);
    expect(screen.getByText(
      "存在中断未结预留，付费模型已自动安全锁定（未超出总预算）",
    )).toBeDefined();
    expect(screen.getByText(/可直接选择三席本地 Bot/)).toBeDefined();
    expect(screen.getByText(/最坏预留额 \$0.3049152/).textContent)
      .toContain("不重置总上限 $2.00");
    expect(screen.getByText(/总费用 未知/)).toBeDefined();
    expect(screen.getByRole("button", { name: "保守核销预留并解封 DeepSeek" }))
      .toHaveProperty("disabled", false);
  });
  it.each(["running", "paused", "error"] as const)(
    "requires stopping a %s game before reconciling", (phase) => {
      const props = fixture(phase);
      render(<SpendingLock {...props} />);
      expect(screen.getByRole("button")).toHaveProperty("disabled", true);
      expect(screen.getByText(/核销前请先停止当前对局/)).toBeDefined();
    },
  );
  it("disables paid start and leaves local bot start available", () => {
    const { controller, snapshot } = fixture();
    const props = { controller, snapshot, change: vi.fn() };
    const view = render(<SetupControls {...props} players={[...MIXED]} />);
    expect(screen.getByRole("button", { name: /开始新一局/ }))
      .toHaveProperty("disabled", true);
    view.rerender(<SetupControls {...props}
      players={["greedy_bot", "random_bot", "greedy_bot"]} />);
    expect(screen.getByRole("button", { name: /开始新一局/ }))
      .toHaveProperty("disabled", false);
  });
  it("hides the action after unlock and disables it while busy or offline", () => {
    const { controller, snapshot } = fixture();
    const view = render(<SpendingLock controller={controller}
      snapshot={{ ...snapshot, busy: true }} />);
    expect(screen.getByRole("button")).toHaveProperty("disabled", true);
    view.rerender(<SpendingLock controller={controller}
      snapshot={{ ...snapshot, connection: "failed" }} />);
    expect(screen.getByRole("button")).toHaveProperty("disabled", true);
    view.rerender(<SpendingLock controller={controller}
      snapshot={{ ...snapshot, status: status() }} />);
    expect(screen.queryByRole("button")).toBeNull();
  });
  it("only performs one explicit write after consent", async () => {
    const api = fakeApi(status({ spending_blocked: true }));
    const pending = deferred<ArenaStatus>();
    vi.mocked(api.reconcile).mockReturnValue(pending.promise);
    const controller = new ArenaController(api);
    controller.start();
    await settled();
    const snapshot = controller.getSnapshot();
    render(<SpendingLock controller={controller} snapshot={snapshot} />);
    await act(async () => {
      fireEvent.click(screen.getByRole("button"));
      fireEvent.click(screen.getByRole("button"));
      await settled();
    });
    expect(api.reconcile).toHaveBeenCalledTimes(1);
    expect(api.create).not.toHaveBeenCalled();
    controller.stop();
    pending.resolve(status());
    await settled();
  });
});
