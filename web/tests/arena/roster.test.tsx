import { defaultRoles } from "../../src/controls/settings/role-plan";
/** The selectors use only configured types; fixtures never contact an upstream. */
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ArenaPage } from "../../src/pages/ArenaPage";
import { fakeApi, settled, status } from "./test-support";
import { ShowmatchPage } from "../../src/pages/ShowmatchPage";
import { api } from "../showmatch/test-support";
import { CHIBIS, chibiFor } from "../../src/stage/characters/chibi-assets";
import type { SeatPresentation } from "../../src/shared/types";
import { SessionInfo } from "../../src/controls/arena/SessionInfo";
import { ArenaController } from "../../src/arena/session/controller";
import { ShowmatchInfo } from "../../src/controls/showmatch/ShowmatchInfo";
import { live as showmatchLive } from "../showmatch/test-support";

vi.mock("../../src/stage/render/SceneBackground", () => ({ SceneBackground: () => null }));
beforeEach(() => { vi.useFakeTimers(); window.history.replaceState(null, "", "/"); });
afterEach(() => { cleanup(); vi.useRealTimers(); });
const configured = ["deepseek", "openai", "claude", "gemini", "greedy_bot", "random_bot"] as const;
async function ready() { await act(async () => settled());
  const trigger = screen.queryByRole("button", { name: "☷ 选手与设置" });
  if (trigger?.getAttribute("aria-expanded") === "false") fireEvent.click(trigger);
}

it("creates classic independent Codex/Claude/Gemini seats only with explicit budget off", async () => {
  const service = fakeApi(status({ deepseek_configured: false,
    configured_players: ["openai", "claude", "gemini", "greedy_bot", "random_bot"], budget_limit_enabled: false }));
  render(<ArenaPage api={service} />); await ready();
  expect(screen.getByText(/服务已配置/)).toBeTruthy();
  ["openai", "claude", "gemini"].forEach((value, index) => {
    fireEvent.change(screen.getByRole("combobox", { name: ["地主选手", "农民甲选手", "农民乙选手"][index] }), { target: { value } });
  });
  fireEvent.click(screen.getByRole("button", { name: /开始新一局/ })); await ready();
  expect(service.create).toHaveBeenCalledExactlyOnceWith(["openai", "claude", "gemini"], expect.any(AbortSignal), defaultRoles());
});

it("disables unconfigured gateway options and explains strict unknown pricing", async () => {
  const service = fakeApi(status({ configured_players: ["deepseek", "claude", "greedy_bot", "random_bot"] }));
  render(<ArenaPage api={service} />); await ready();
  const seat = screen.getByRole("combobox", { name: "地主选手" });
  expect(seat.querySelector('option[value="openai"]')).toHaveProperty("disabled", true);
  expect(seat.querySelector('option[value="claude"]')).toHaveProperty("disabled", false);
  fireEvent.change(seat, { target: { value: "claude" } });
  expect(screen.getByRole("button", { name: /开始新一局/ })).toHaveProperty("disabled", true);
  expect(screen.getByText(/网关模型价格未知/)).toBeTruthy();
  expect(service.create).not.toHaveBeenCalled();
});

it("creates the same independent roster in happy-call-rob", async () => {
  const service = api();
  service.config = vi.fn(async () => status({ configured_players: configured, budget_limit_enabled: false }));
  render(<ShowmatchPage api={service} />); await ready();
  ["openai", "claude", "gemini"].forEach((value, index) => {
    fireEvent.change(screen.getByRole("combobox", { name: ["下方席", "左方席", "右方席"][index] }), { target: { value } });
  });
  fireEvent.click(screen.getByRole("button", { name: "开始新一局" })); await ready();
  expect(service.create).toHaveBeenCalledExactlyOnceWith({ mode_id: "happy-call-rob/v1", players: ["openai", "claude", "gemini"], roles: defaultRoles() }, expect.any(AbortSignal));
});

it("maps the gateway identities to the five existing portraits", () => {
  expect(CHIBIS).toEqual(["deepseek", "openai", "claude", "gemini", "bot"]);
  for (const kind of ["openai", "claude", "gemini"])
    expect(chibiFor({ seat: 0, agent_id: "arena-0-" + kind, display_name: kind,
      character: kind, voice: "" } as SeatPresentation)).toBe(kind);
});

it("shows the saved-on unknown lock without promising zero-cost reconciliation", async () => {
  const service = fakeApi(status({ configured_players: configured, spending_blocked: true,
    budget_limit_enabled: true, error: "存在未定价网关历史，费用未知" }));
  render(<ArenaPage api={service} />); await ready();
  expect(screen.getByRole("switch")).toHaveProperty("ariaChecked", "true");
  expect(screen.getByText(/普通保守核销无法清除/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: /保守核销/ })).toBeNull();
  expect(screen.getAllByText("未知").length).toBeGreaterThan(0);
});

it("labels the DeepSeek default separately from the actual classic players", () => {
  const controller = new ArenaController(fakeApi());
  const snapshot = { ...controller.getSnapshot(), connection: "ready" as const,
    status: status({ active_game_id: "arena-models", players: ["openai", "claude", "gemini"] }) };
  render(<SessionInfo snapshot={snapshot} controller={controller} state={null} />);
  expect(screen.getByText(/DeepSeek 服务模型：service-model-id/)).toBeTruthy();
  expect(screen.getByText("本局选手：Codex / OpenAI / Claude / Gemini")).toBeTruthy();
  expect(screen.getByText(/每席可独立选择模型或本地 Bot/)).toBeTruthy();
});

it("shows the happy-call-rob actual model IDs without calling them all DeepSeek", () => {
  const current = showmatchLive();
  current.roster[0] = { ...current.roster[0], provider: "openai", model_id: "gpt-6-luna", display_name: "Codex / OpenAI" };
  render(<ShowmatchInfo snapshot={{ service: null, config: status(), live: current,
    game: current.game_id, connection: "ready", busy: false, uncertain: false, error: "" }} />);
  expect(screen.getByText(/本局选手：Codex \/ OpenAI · gpt-6-luna/)).toBeTruthy();
  expect(screen.getByText(/DeepSeek 服务模型：service-model-id/)).toBeTruthy();
  expect(screen.queryByText(/^服务模型/)).toBeNull();
});
