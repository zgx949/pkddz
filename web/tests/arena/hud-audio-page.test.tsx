/** Production entry points consume HUD facts while audio stays opt-in at home. */
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ArenaPage } from "../../src/pages/ArenaPage";
import { fakeApi, live, settled, status } from "./test-support";

vi.mock("../../src/stage/render/SceneBackground", () => ({ SceneBackground: () => null }));
beforeEach(() => {
  window.history.replaceState(null, "", "/"); vi.useFakeTimers();
});
afterEach(() => {
  cleanup(); vi.useRealTimers(); vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});
async function ready() { await act(settled); }
function playingApi() {
  const api = fakeApi(status({ active_game_id: "t30_bot_public", status: "running" }));
  const value = live();
  value.state.budget = { time_left_ms: 12000, queries_left: 16, submits_left: 2 };
  vi.mocked(api.live).mockResolvedValue(value);
  return api;
}
it("mounts one silent control and the real current-turn clock at home", async () => {
  const context = vi.fn(); vi.stubGlobal("AudioContext", context);
  const api = playingApi(); const page = render(<ArenaPage api={api} />);
  await ready();
  expect(page.container.querySelectorAll(".stage-audio-control")).toHaveLength(1);
  expect(screen.getByRole("img", { name: /行动剩余 12 秒/ })).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "开启声音" }));
  expect(context).not.toHaveBeenCalled();
  expect(api.create).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "暂停画面" }));
  expect(screen.queryByRole("img", { name: /行动剩余 \d/ })).toBeNull();
  expect(screen.getByRole("img", { name: "行动剩余 -- 秒" })).toBeDefined();
  expect(api.control).not.toHaveBeenCalled();
});
it("uses read-only connectivity and an explicit silent audio entry", async () => {
  const context = vi.fn(); vi.stubGlobal("AudioContext", context);
  const api = playingApi();
  window.history.replaceState(null, "", "/?arena=stage&game=t30_bot_public");
  const page = render(<ArenaPage api={api} />); await ready();
  expect(screen.getByRole("img", { name: /行动剩余 12 秒/ })).toBeDefined();
  expect(page.container.querySelectorAll("button,input,select")).toHaveLength(4);
  expect(screen.getByRole("button", { name: "开启声音" })).toBeDefined();
  expect(screen.getByRole("button", { name: "内心弹幕：开" })).toBeDefined();
  expect(screen.getByRole("checkbox", { name: "背景音乐" })).toBeDefined();
  expect(screen.getByRole("slider", { name: "音乐音量" })).toBeDefined();
  vi.mocked(api.live).mockRejectedValue(new Error("synthetic offline"));
  await act(() => vi.advanceTimersByTimeAsync(500));
  expect(page.container.querySelector(".hud-clock")?.getAttribute("data-frozen"))
    .toBe("true");
  expect(context).not.toHaveBeenCalled();
  expect(api.create).not.toHaveBeenCalled();
  expect(api.control).not.toHaveBeenCalled();
  expect(api.status).not.toHaveBeenCalled();
});
it("render and no-WebAudio environments keep the homepage silent", async () => {
  const context = vi.fn(); vi.stubGlobal("AudioContext", context);
  window.history.replaceState(null, "", "/?render=1");
  const page = render(<ArenaPage api={playingApi()} />); await ready();
  expect(screen.getByRole("button", { name: "开启声音" }).hasAttribute("disabled"))
    .toBe(true);
  expect(context).not.toHaveBeenCalled(); page.unmount();
  vi.stubGlobal("AudioContext", undefined);
  render(<ArenaPage api={playingApi()} />); await ready();
  expect(screen.getByText(/当前环境保持静音/)).toBeDefined();
});
