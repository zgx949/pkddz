import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ArenaPage } from "../../../src/pages/ArenaPage";
import { ShowmatchPage } from "../../../src/pages/ShowmatchPage";
import { api as showmatchApi, live as showmatchLive, receipt } from "../../showmatch/test-support";
import { fakeApi, live, settled, status } from "../../arena/test-support";
import { HappyLayout } from "../../../src/table/happy/HappyLayout";
import { ProviderCatalog } from "../../../src/controls/settings/ProviderSettings";
import { offlineInspection } from "../../arena/inspection-test-support";
import type { AudioControl } from "../../../src/audio/useStageAudio";

afterEach(() => { vi.useRealTimers(); history.replaceState({}, "", "/"); });
const message = "右方席接口超时，本回合本地保底";
const modes = ["classic", "happy"] as const;
type FaultStatus = "running" | "error" | "paused" | "stopped";

function page(mode: typeof modes[number], state: FaultStatus = "running", blocked = false, requestFailed = false) {
  history.replaceState({}, "", mode === "classic" ? "/" : "/?mode=happy-call-rob");
  if (mode === "classic") {
    const current = live("3", { status: state, error: message });
    const api = fakeApi(status({ active_game_id: current.game_id, status: state, error: message, spending_blocked: blocked }));
    vi.mocked(api.live).mockResolvedValue(current);
    if (requestFailed) vi.mocked(api.live).mockRejectedValue(new Error("request failed"));
    return <ArenaPage api={api} />;
  }
  const api = showmatchApi();
  const current = showmatchLive({ status: state, error: message });
  vi.mocked(api.status).mockResolvedValue({ enabled: true, active: receipt({ game_id: current.game_id, status: state }) });
  vi.mocked(api.config).mockResolvedValue(status({ spending_blocked: blocked }));
  vi.mocked(api.live).mockResolvedValue(current);
  if (requestFailed) vi.mocked(api.live).mockRejectedValue(new Error("request failed"));
  return <ShowmatchPage api={api} />;
}

it.each(modes)("keeps %s running fallback soft, dismissible and hidden after four seconds", async (mode) => {
  vi.useFakeTimers();
  render(page(mode)); await act(settled);
  expect(screen.queryByLabelText("对局故障提示")).toBeNull();
  expect(screen.queryByText(/对局需要处理/)).toBeNull();
  expect(screen.getByRole("status", { name: "对局继续提示" }).textContent).toContain("对局继续中");
  await act(() => vi.advanceTimersByTimeAsync(4000));
  expect(screen.queryByLabelText("对局继续提示")).toBeNull();
  await act(() => vi.advanceTimersByTimeAsync(1000));
  expect(screen.queryByLabelText("对局继续提示")).toBeNull();
});

it.each(modes)("allows closing the %s running notice without stopping the game", async (mode) => {
  vi.useFakeTimers(); render(page(mode)); await act(settled);
  fireEvent.click(screen.getByRole("button", { name: "关闭对局继续提示" }));
  await act(() => vi.advanceTimersByTimeAsync(1000));
  expect(screen.queryByLabelText("对局继续提示")).toBeNull();
  expect(screen.queryByLabelText("对局故障提示")).toBeNull();
});

it.each(modes.flatMap((mode) => ["error", "paused", "stopped"].map((state) => [mode, state] as const)))
  ("retains full %s fault actions when status is %s with an error", async (mode, state) => {
    render(page(mode, state as FaultStatus)); await act(settled);
    expect(screen.getByLabelText("对局故障提示").textContent).toContain(message);
    expect(screen.getByRole("button", { name: "查看报错日志" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "重开一局" })).toBeTruthy();
    expect(screen.queryByLabelText("对局继续提示")).toBeNull();
  });

it.each(modes)("keeps the %s budget lock blocking even while running", async (mode) => {
  render(page(mode, "running", true)); await act(settled);
  expect(screen.getByLabelText("对局故障提示")).toBeTruthy();
  expect(screen.getByRole("button", { name: "去调预算" })).toBeTruthy();
  expect(screen.queryByLabelText("对局继续提示")).toBeNull();
});

it.each(modes)("keeps a failed %s service request blocking while status is running", async (mode) => {
  render(page(mode, "running", false, true)); await act(settled);
  expect(screen.getByLabelText("对局故障提示").textContent).toContain("连接");
  expect(screen.getByRole("button", { name: "核对操作结果" })).toBeTruthy();
  expect(screen.queryByLabelText("对局继续提示")).toBeNull();
});

it("clears recovered notices immediately and opens the audit drawer on demand", async () => {
  const audio = { snapshot: { mode: "muted", issue: null }, enable: async () => {}, mute: () => {} } as AudioControl;
  const specimen = (notice: string) => <ProviderCatalog api={offlineInspection()}>
    <HappyLayout mode="classic" game="visual-sample" connected active audio={audio} limited={false}
      lineup="Gemini" settings={null} notice={notice} inspection={offlineInspection()}>牌桌</HappyLayout>
  </ProviderCatalog>;
  const view = render(specimen(message));
  fireEvent.click(screen.getByText(/本回合已自动保底/));
  await screen.findByText("本局故障 · 1 条");
  fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
  view.rerender(specimen(""));
  expect(screen.queryByLabelText("对局继续提示")).toBeNull();
  view.rerender(specimen("下一回合接口失败"));
  expect(screen.getByLabelText("对局继续提示")).toBeTruthy();
});
