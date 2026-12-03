import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ShowmatchPage } from "../../src/pages/ShowmatchPage";
import { ShowmatchError } from "../../src/showmatch/session/decode";
import { api, live, receipt } from "./test-support";
import { status } from "../arena/test-support";
vi.mock("../../src/stage/render/SceneBackground", () => ({ SceneBackground: () => null }));
function lockedService() {
  const service = api();
  let active = receipt({ status: "error" });
  let config = status({ spending_blocked: true, spent_usd: null, reserved_usd: "0.3" });
  let picture = live({ status: "error", spending_blocked: true, spent_usd: null,
    error: "Showmatch control unavailable" });
  vi.mocked(service.status).mockImplementation(async () => ({ enabled: true, active }));
  vi.mocked(service.config).mockImplementation(async () => config);
  vi.mocked(service.live).mockImplementation(async () => picture);
  vi.mocked(service.control).mockImplementation(async () => {
    active = receipt({ status: "stopped" });
    picture = { ...picture, status: "stopped", error: null };
    return active;
  });
  function unlock() {
    config = status({ spending_blocked: false, spent_usd: "0.3", reserved_usd: "0" });
    picture = { ...picture, spending_blocked: false, spent_usd: "0.3", reserved_usd: "0" };
    return config;
  }
  vi.mocked(service.reconcile).mockImplementation(async () => unlock());
  return { service, unlock };
}
function button(name: string) { return screen.getByText(name) as HTMLButtonElement; }
it.each(["停止本场", "保守核销并解封"])(
  "allows %s after a normal-stop 503 and a confirmed read of the same error game", async (action) => {
    const { service } = lockedService();
    vi.mocked(service.control).mockRejectedValueOnce(new ShowmatchError("stop pending", 503));
    render(<ShowmatchPage api={service} />);
    fireEvent.click(screen.getByRole("button", { name: "☷ 选手与设置" }));
    await waitFor(() => expect(button("停止本场").disabled).toBe(false));
    fireEvent.click(button("停止本场"));
    await waitFor(() => expect(service.control).toHaveBeenCalledOnce());
    fireEvent.click(button("重新核对连接"));
    await waitFor(() => {
      expect(button("停止本场").disabled).toBe(false);
      expect(button("保守核销并解封").disabled).toBe(false);
    });
    expect(button("开始新一局").disabled).toBe(true);
    fireEvent.click(button(action)); fireEvent.click(button(action));
    await waitFor(() => expect(service.control).toHaveBeenCalledTimes(2));
    if (action === "保守核销并解封")
      await waitFor(() => expect(service.reconcile).toHaveBeenCalledOnce());
    else expect(service.reconcile).not.toHaveBeenCalled();
    expect(service.create).not.toHaveBeenCalled();
  },
);
it.each(["stop", "reconcile"])(
  "keeps the specific recovery failure visible across blocked polls after %s fails", async (stage) => {
    const { service, unlock } = lockedService();
    if (stage === "stop") vi.mocked(service.control).mockRejectedValue(new Error("stop failed"));
    else vi.mocked(service.reconcile).mockRejectedValue(new Error("ledger failed"));
    render(<ShowmatchPage api={service} />);
    fireEvent.click(screen.getByRole("button", { name: "☷ 选手与设置" }));
    await waitFor(() => expect(button("保守核销并解封").disabled).toBe(false));
    fireEvent.click(button("保守核销并解封"));
    await waitFor(() => expect(screen.getByText(/解封尚未完成/)).toBeTruthy());
    fireEvent.click(button("重新核对连接"));
    await waitFor(() => expect(vi.mocked(service.config).mock.calls.length).toBeGreaterThanOrEqual(3));
    expect(screen.getByText(/解封尚未完成/)).toBeTruthy();
    expect(button("保守核销并解封").disabled).toBe(false);
    if (stage === "stop") expect(service.reconcile).not.toHaveBeenCalled();
    unlock(); fireEvent.click(button("重新核对连接"));
    await waitFor(() => expect(screen.queryByText(/解封尚未完成/)).toBeNull());
  },
);
