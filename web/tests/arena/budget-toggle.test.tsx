import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ArenaPage } from "../../src/pages/ArenaPage";
import { ShowmatchPage } from "../../src/pages/ShowmatchPage";
import { createArenaApi } from "../../src/api/arena/api";
import { createShowmatchApi } from "../../src/api/showmatch/api";
import { json, status } from "./test-support";
vi.mock("../../src/stage/render/SceneBackground", () => ({ SceneBackground: () => null }));
afterEach(() => { cleanup(); history.replaceState({}, "", "/"); });

it.each(["classic", "showmatch"])("toggles %s limits through POST and clears the lock immediately", async (mode) => {
  let current = status({ spending_blocked: true, spent_usd: null });
  const fetcher = vi.fn(async (path: string | URL | Request, init?: RequestInit) => {
    if (init?.method === "POST") {
      const input = JSON.parse(init.body as string) as { budget_limit_enabled: boolean };
      current = { ...current, ...input, spending_blocked: input.budget_limit_enabled,
        spent_usd: input.budget_limit_enabled ? null : "0" };
    }
    if (String(path) === "/api/showmatch/status") return json({ enabled: true, active: null });
    return json(current);
  });
  if (mode === "classic") render(<ArenaPage api={createArenaApi(fetcher)} />);
  else {
    render(<ShowmatchPage api={createShowmatchApi(fetcher)} />);
  }
  // Budget locks now stay on the table until the user explicitly opens setup.
  fireEvent.click(screen.getByRole("button", { name: "☷ 选手与设置" }));
  await waitFor(() => expect(screen.getByRole("switch")).toHaveProperty("disabled", false));
  if (mode === "showmatch")
    fireEvent.change(screen.getByLabelText("下方席"), { target: { value: "deepseek" } });
  expect(screen.getByText(/付费模型已自动安全锁定/)).toBeTruthy();
  expect(screen.getByRole("button", { name: /开始新一局/ })).toHaveProperty("disabled", true);
  fireEvent.click(screen.getByRole("switch", { name: "预算限制：已开启" }));
  await waitFor(() => expect(screen.getByText("预算限制已关闭（不限额 · 测试畅通）")).toBeTruthy());
  expect(screen.queryByText(/付费模型已自动安全锁定/)).toBeNull();
  expect(screen.getByRole("button", { name: /开始新一局/ })).toHaveProperty("disabled", false);
  expect(screen.getByText("调预算")).toBeTruthy();
  fireEvent.click(screen.getByRole("switch", { name: "预算限制：已关闭" }));
  await waitFor(() => expect(screen.getByText(/付费模型已自动安全锁定/)).toBeTruthy());
  expect(screen.getByRole("button", { name: /开始新一局/ })).toHaveProperty("disabled", true);
  const writes = fetcher.mock.calls.filter(([, init]) => init?.method === "POST");
  expect(writes).toHaveLength(2);
  expect(writes.map(([path, init]) => [path, JSON.parse(init!.body as string)]))
    .toEqual([["/api/arena/budget", { budget_limit_enabled: false }],
      ["/api/arena/budget", { budget_limit_enabled: true }]]);
  expect(writes[0]![1]!.headers).toEqual({
    "Content-Type": "application/json", "X-Arena-Request": "1",
  });
});
