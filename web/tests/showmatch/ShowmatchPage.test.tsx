import { defaultRoles } from "../../src/controls/settings/role-plan";
import { act, fireEvent, render, renderHook, screen, waitFor }
  from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ShowmatchPage } from "../../src/pages/ShowmatchPage";
import { api } from "./test-support";
import { useShowmatchAudio } from "../../src/showmatch/view/use-showmatch-audio";
import { ShowmatchPlayback } from "../../src/showmatch/view/playback";
import { harness, click } from "../audio/test-support";
vi.mock("../../src/stage/render/SceneBackground", () => ({ SceneBackground: () => null }));
afterEach(() => history.replaceState({}, "", "/"));
it("reads config, defaults to bots, and writes once per click", async () => {
  history.replaceState({}, "", "/?mode=happy-call-rob");
  const service = api(); render(<ShowmatchPage api={service} />);
  await waitFor(() => expect((screen.getByText("开始新一局") as HTMLButtonElement)
    .disabled).toBe(false));
  expect(service.create).not.toHaveBeenCalled();
  expect(service.config).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByText("开始新一局"));
  await waitFor(() => expect(service.create).toHaveBeenCalledOnce());
  expect(vi.mocked(service.create).mock.calls[0]?.[0]).toEqual({
    mode_id: "happy-call-rob/v1", players: ["greedy_bot", "greedy_bot", "random_bot"], roles: defaultRoles(),
  });
  expect(screen.getByText("开启声音").getAttribute("aria-pressed")).toBe("false");
});
it("reports opt-in unavailable without offering old Arena creation", async () => {
  const service = api();
  vi.mocked(service.status).mockRejectedValue(new Error("disabled"));
  render(<ShowmatchPage api={service} />);
  fireEvent.click(screen.getByRole("button", { name: "☷ 选手与设置" }));
  await waitFor(() => expect(screen.getByText(/叫抢服务连接失败/)).toBeTruthy());
  expect((screen.getByText("开始新一局") as HTMLButtonElement).disabled).toBe(true);
  expect(service.create).not.toHaveBeenCalled();
});
it("releases on pagehide and returns silently on pageshow", async () => {
  const h = harness();
  const factory = vi.fn(() => h.runtime);
  const playback = new ShowmatchPlayback();
  const hook = renderHook(() => useShowmatchAudio(playback.getSnapshot(), true,
    { audioFactory: factory, available: () => true }));
  await act(async () => hook.result.current.enable(click));
  expect(factory).toHaveBeenCalledOnce();
  act(() => window.dispatchEvent(new Event("pagehide")));
  expect(h.runtime.close).toHaveBeenCalledOnce();
  act(() => window.dispatchEvent(new Event("pageshow")));
  expect(hook.result.current.snapshot.mode).toBe("muted");
  expect(factory).toHaveBeenCalledOnce();
  hook.unmount();
});
