import { defaultRoles } from "../../src/controls/settings/role-plan";
/** Test-only UI doubles never call a provider or create a fixture runtime route. */
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ArenaPage } from "../../src/pages/ArenaPage";
import { ALL_DEEPSEEK, MIXED } from "../../src/arena/session/types";
import { fakeApi, live, settled, status } from "./test-support";

vi.mock("../../src/stage/render/SceneBackground", () => ({ SceneBackground: () => null }));
beforeEach(() => {
  window.history.replaceState(null, "", "/");
  vi.useFakeTimers();
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});
async function ready() {
  await act(async () => {
    await settled();
  });
  const drawer = screen.queryByRole("button", { name: "☷ 选手与设置" });
  if (drawer?.getAttribute("aria-expanded") === "false") fireEvent.click(drawer);
}

describe("minimal Chinese Arena homepage", () => {
  it("applies shared budget settings beside the classic metering", async () => {
    const api = fakeApi();
    render(<ArenaPage api={api} />);
    await ready();
    fireEvent.click(within(screen.getByRole("complementary", { name: "选手与设置" })).getByText("调预算"));
    fireEvent.click(screen.getByText("$10 / $100"));
    fireEvent.click(screen.getByText("保存生效"));
    await ready();
    expect(api.budget).toHaveBeenCalledExactlyOnceWith(
      { game_cap_usd: "10", total_cap_usd: "100" }, expect.any(AbortSignal),
    );
    expect(screen.getByText("单局 $10")).toBeTruthy();
    expect(screen.getByText("总计 $100")).toBeTruthy();
  });
  it("shows undealt seats, defaults and professional navigation", async () => {
    const api = fakeApi();
    const view = render(<ArenaPage api={api} />);
    await ready();
    expect(screen.getByRole("heading", { level: 1 }).textContent).toContain("经典斗地主擂台");
    expect(view.container.querySelectorAll(".happy-idle-name")).toHaveLength(3);
    expect(screen.getByRole("combobox", { name: "地主选手" })).toHaveProperty(
      "value",
      "deepseek",
    );
    expect(screen.getByRole("combobox", { name: "农民甲选手" })).toHaveProperty(
      "value",
      "greedy_bot",
    );
    expect(screen.getByRole("link", { name: /专业导演台/ }).getAttribute("href")).toBe(
      "/director",
    );
    expect(screen.getByRole("link", { name: /专业舞台/ }).getAttribute("href")).toBe(
      "/stage",
    );
    expect(screen.queryByRole("link", { name: /本局大屏/ })).toBeNull();
    expect(
      view.container.querySelectorAll(
        "input:not([type=range]):not([type=checkbox]),textarea",
      ),
    ).toHaveLength(3);
    expect(screen.getAllByRole("checkbox")).toHaveLength(1);
    expect(screen.getByRole("checkbox", { name: "背景音乐" })).toBeDefined();
    expect(view.container.textContent).not.toMatch(/token|deepseek-chat|已连接真实/);
    expect(api.create).not.toHaveBeenCalled();
  });
  it("creates one game with the chosen preset", async () => {
    const api = fakeApi();
    render(<ArenaPage api={api} />);
    await ready();
    fireEvent.click(screen.getByRole("button", { name: "全 DeepSeek" }));
    expect(api.create).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: /开始新一局/ }));
    await ready();
    expect(api.create).toHaveBeenCalledExactlyOnceWith(
      ALL_DEEPSEEK,
      expect.any(AbortSignal),
      defaultRoles(),
    );
    fireEvent.click(screen.getByRole("button", { name: "混合对局" }));
    expect(api.create).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("link", { name: /本局大屏/ }).getAttribute("href")).toBe(
      "/?arena=stage&game=t30_bot_public",
    );
    expect(screen.getByRole("link", { name: /专业导演台/ }).getAttribute("href")).toBe(
      "/director?game_id=t30_bot_public",
    );
  });
  it("offers local players and preserves unknown fees", async () => {
    const api = fakeApi(status({ deepseek_configured: false }));
    render(<ArenaPage api={api} />);
    await ready();
    expect(screen.getByRole("button", { name: /开始新一局/ })).toHaveProperty(
      "disabled",
      true,
    );
    fireEvent.change(screen.getByRole("combobox", { name: "地主选手" }), {
      target: { value: "random_bot" },
    });
    expect(screen.getByRole("button", { name: /开始新一局/ })).toHaveProperty(
      "disabled",
      false,
    );
    expect(screen.getByText(/模型：service-model-id/)).toBeDefined();
    expect(screen.getAllByText("未知").length).toBeGreaterThan(0);
    expect(screen.getByText(/单局 \$0.50/)).toBeDefined();
  });
  it("shows hands and separates picture pause from service pause", async () => {
    const api = fakeApi(
      status({ active_game_id: "t30_bot_public", status: "running" }),
    );
    const view = render(<ArenaPage api={api} />);
    await ready();
    expect(view.container.querySelectorAll(".stage-seat")).toHaveLength(3);
    expect(view.container.querySelectorAll(".stage-seat .stage-card")).toHaveLength(54);
    expect(view.container.querySelectorAll(".stage-score")).toHaveLength(3);
    expect(screen.getByText(/地主正在思考/)).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "暂停画面" }));
    expect(screen.getByText("◷ 正在回放")).toBeDefined();
    expect(api.control).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "暂停对局" }));
    await ready();
    expect(api.control).toHaveBeenCalledExactlyOnceWith(
      "t30_bot_public",
      "pause",
      expect.any(AbortSignal),
    );
    expect(screen.getByText("画面回放不影响对局运行")).toBeDefined();
  });
  it("keeps seek in replay until explicitly returning to live", async () => {
    const api = fakeApi(
      status({ active_game_id: "t30_bot_public", status: "running" }),
    );
    render(<ArenaPage api={api} />);
    await ready();
    fireEvent.change(screen.getByRole("slider", { name: "回看本局" }), {
      target: { value: "100" },
    });
    vi.mocked(api.live).mockResolvedValue(live("5"));
    await act(() => vi.advanceTimersByTimeAsync(500));
    expect(screen.getByText("◷ 正在回放")).toBeDefined();
    expect(screen.getByRole("slider", { name: "回看本局" }))
      .toHaveProperty("value", "100");
    fireEvent.click(screen.getByRole("button", { name: "返回直播" }));
    expect(screen.getByText("● 跟随直播")).toBeDefined();
    expect(screen.getByRole("slider", { name: "回看本局" }))
      .toHaveProperty("value", "800");
  });
  it("shows disabled and failed services honestly", async () => {
    const api = fakeApi(status({ enabled: false }));
    const view = render(<ArenaPage api={api} />);
    await ready();
    expect(screen.getByText("对局服务尚未启用")).toBeDefined();
    expect(screen.getByRole("button", { name: /开始新一局/ })).toHaveProperty(
      "disabled",
      true,
    );
    view.unmount();
    vi.mocked(api.status).mockRejectedValue(new Error("offline"));
    render(<ArenaPage api={api} />);
    await ready();
    expect(screen.getByText("对局服务连接失败")).toBeDefined();
    expect(screen.getByRole("alert").textContent).toContain("无法连接");
    expect(api.create).not.toHaveBeenCalled();
    expect(MIXED[0]).toBe("deepseek");
  });
});
