/** Both forms block raw controls, and a confirmed classic 422 permits one corrected retry. */
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ArenaPage } from "../../src/pages/ArenaPage";
import { ShowmatchPage } from "../../src/pages/ShowmatchPage";
import { api as happyApi } from "../showmatch/test-support";
import { deferred, fakeApi, json, live, settled, status } from "./test-support";
import { createArenaApi } from "../../src/api/arena/api";
import { readPlan, ROLE_STORAGE_KEY } from "../../src/controls/settings/role-plan";
import { roleOptions } from "../../src/shared/contract-samples";

beforeEach(() => {
  const storage = new Map<string, string>();
  vi.stubGlobal("localStorage", { getItem: (key: string) => storage.get(key) ?? null,
    setItem: (key: string, value: string) => storage.set(key, value) });
  vi.stubGlobal("fetch", vi.fn(async () => json(roleOptions)));
  window.history.replaceState(null, "", "/");
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
async function openDrawer() {
  await act(settled);
  const button = screen.getByRole("button", { name: "☷ 选手与设置" });
  if (button.getAttribute("aria-expanded") === "false") fireEvent.click(button);
}
const start = () => screen.getByRole("button", { name: /开始新一局/ });
const save = () => screen.getByRole("button", { name: "保存本机方案" });
it.each(["classic", "happy"])("%s blocks trailing newline, preserves saved input and submits only corrected text", async (mode) => {
  const classic = fakeApi(); const happy = happyApi();
  const page = () => mode === "classic" ? <ArenaPage api={classic} /> : <ShowmatchPage api={happy} />;
  const mounted = render(page()); await openDrawer();
  fireEvent.change(screen.getByLabelText("物理席 A人设"), { target: { value: "custom" } });
  fireEvent.change(screen.getByLabelText("物理席 A自定义人设"), { target: { value: "温柔幽默，说话简短\n" } });
  expect(save()).toHaveProperty("disabled", true); expect(start()).toHaveProperty("disabled", true);
  expect(screen.getByRole("alert").textContent).toMatch(/换行.*Tab/);
  fireEvent.click(save()); expect(readPlan()).toBeNull();
  expect(classic.create).not.toHaveBeenCalled(); expect(happy.create).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("物理席 A自定义人设"), { target: { value: "温柔幽默，说话简短" } });
  fireEvent.click(save()); expect(readPlan()?.roles[0].custom_style).toBe("温柔幽默，说话简短");
  const stored = window.localStorage.getItem(ROLE_STORAGE_KEY);
  fireEvent.change(screen.getByLabelText("物理席 A自定义人设"), { target: { value: "\t温柔幽默" } });
  fireEvent.click(save()); expect(window.localStorage.getItem(ROLE_STORAGE_KEY)).toBe(stored);
  mounted.unmount(); render(page()); await openDrawer();
  expect(screen.getByLabelText("物理席 A自定义人设")).toHaveProperty("value", "温柔幽默，说话简短");
  fireEvent.click(start()); await act(settled);
  const calls = mode === "classic" ? vi.mocked(classic.create).mock.calls : vi.mocked(happy.create).mock.calls;
  expect(calls).toHaveLength(1);
  const role = mode === "classic" ? vi.mocked(classic.create).mock.calls[0]![2]![0]
    : vi.mocked(happy.create).mock.calls[0]![0].roles![0];
  expect(role.custom_style).toBe("温柔幽默，说话简短");
});
it("clears stale custom text on preset change and allows a full Unicode name", async () => {
  render(<ArenaPage api={fakeApi()} />); await openDrawer();
  fireEvent.change(screen.getByLabelText("物理席 A昵称"), { target: { value: "😀".repeat(16) } });
  expect(screen.getByLabelText("物理席 A昵称")).toHaveProperty("maxLength", 32);
  fireEvent.change(screen.getByLabelText("物理席 A人设"), { target: { value: "custom" } });
  fireEvent.change(screen.getByLabelText("物理席 A自定义人设"), { target: { value: "文字\n" } });
  fireEvent.change(screen.getByLabelText("物理席 A人设"), { target: { value: "neutral" } });
  expect(screen.queryByLabelText("物理席 A自定义人设")).toBeNull();
  expect(save()).toHaveProperty("disabled", false);
  fireEvent.click(save()); expect(readPlan()?.roles[0]).toMatchObject({ persona_id: "neutral", custom_style: "" });
});
it("keeps a confirmed 422 editable and serializes one corrected retry", async () => {
  const first = deferred<Response>(); const second = deferred<Response>();
  let posts = 0; let current = status();
  const fetcher = vi.fn<typeof fetch>(async (path, init) => {
    if (init?.method === "POST") { posts++; return posts === 1 ? first.promise : second.promise; }
    if (String(path).endsWith("/live")) return json(live());
    return json(current);
  });
  render(<ArenaPage api={createArenaApi(fetcher)} />); await openDrawer();
  const firstButton = start(); fireEvent.click(firstButton); fireEvent.click(firstButton); await act(settled);
  expect(posts).toBe(1);
  await act(async () => { first.resolve(json({ detail: "Invalid request" }, 422)); await settled(); });
  await waitFor(() => expect(start()).toHaveProperty("disabled", false));
  expect(screen.getByRole("alert").textContent).toMatch(/角色或开局参数/);
  expect(screen.getByRole("alert").textContent).not.toMatch(/结果待核对|预算/);
  fireEvent.click(screen.getByRole("button", { name: "核对操作结果" }));
  await act(settled); expect(posts).toBe(1);
  fireEvent.change(screen.getByLabelText("物理席 A昵称"), { target: { value: "修正后的掌柜" } });
  const retryButton = start(); fireEvent.click(retryButton); fireEvent.click(retryButton); await act(settled); expect(posts).toBe(2);
  current = status({ active_game_id: "t30_bot_public", status: "running" });
  await act(async () => { second.resolve(json(current)); await settled(); });
  expect(posts).toBe(2); expect(screen.queryByText(/结果待核对/)).toBeNull();
  expect(start()).toHaveProperty("disabled", true);
});
