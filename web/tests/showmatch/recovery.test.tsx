import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ShowmatchPage } from "../../src/pages/ShowmatchPage";
import { api, live, receipt } from "./test-support";
import { status } from "../arena/test-support";
vi.mock("../../src/stage/render/SceneBackground", () => ({ SceneBackground: () => null }));
it("stops the failed game, reconciles the shared ledger and enables a new game", async () => {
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
  vi.mocked(service.reconcile).mockImplementation(async () => {
    config = status({ spending_blocked: false, spent_usd: "0.3", reserved_usd: "0" });
    picture = { ...picture, spending_blocked: false, spent_usd: "0.3", reserved_usd: "0" };
    return config;
  });
  render(<ShowmatchPage api={service} />);
  await waitFor(() => expect(screen.getByText("保守核销并解封")).toBeTruthy());
  expect(screen.queryByText("Showmatch control unavailable")).toBeNull();
  fireEvent.click(screen.getByText("保守核销并解封"));
  await waitFor(() => expect(service.reconcile).toHaveBeenCalledOnce());
  expect(service.control).toHaveBeenCalledWith(active.game_id, "stop", expect.any(AbortSignal));
  expect(vi.mocked(service.control).mock.invocationCallOrder[0])
    .toBeLessThan(vi.mocked(service.reconcile).mock.invocationCallOrder[0]!);
  await waitFor(() => expect((screen.getByText("开始新一局") as HTMLButtonElement).disabled).toBe(false));
  fireEvent.click(screen.getByText("开始新一局"));
  await waitFor(() => expect(service.create).toHaveBeenCalledOnce());
});
it("saves a shared budget from the happy call rob page", async () => {
  const service = api();
  vi.mocked(service.budget).mockImplementation(async (input) => {
    vi.mocked(service.config).mockResolvedValue(status(input));
    return status(input);
  });
  render(<ShowmatchPage api={service} />);
  await waitFor(() => expect((screen.getByText("开始新一局") as HTMLButtonElement).disabled).toBe(false));
  fireEvent.click(screen.getByRole("button", { name: "☷ 选手与设置" }));
  fireEvent.click(screen.getByRole("button", { name: "调预算", expanded: false }));
  fireEvent.click(screen.getByText("$50 / $500"));
  fireEvent.click(screen.getByText("保存生效"));
  await waitFor(() => expect(screen.getByText(/每局上限 \$50/)).toBeTruthy());
  expect(service.budget).toHaveBeenCalledWith({ game_cap_usd: "50", total_cap_usd: "500" },
    expect.any(AbortSignal));
});
