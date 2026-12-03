import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { AuditDrawer } from "../../src/audit/inspection/AuditDrawer";
import { ProviderCatalog, ProviderSettings } from "../../src/controls/settings/ProviderSettings";
import { createInspectionApi, InspectionError, validBaseUrl, type ProviderInput } from "../../src/audit/inspection/inspection-api";
import { exampleCalls, exampleProviders, offlineInspection } from "./inspection-test-support";
import { SetupControls } from "../../src/controls/arena/SetupControls";
import { status, json, settled } from "./test-support";
import { HappyLayout } from "../../src/table/happy/HappyLayout";
import type { AudioControl } from "../../src/audio/useStageAudio";
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

it("loads recent games, locks onto current game, pins failures and filters physical seats and phase", async () => {
  const api = offlineInspection(); api.calls = vi.fn(api.calls);
  render(<AuditDrawer game="visual-sample" running={false} close={() => {}} api={api} />);
  await screen.findByText("本局故障 · 1 条");
  expect(screen.getByLabelText("当前对局")).toHaveProperty("value", "visual-sample");
  expect(api.calls).toHaveBeenCalledWith("visual-sample", 0, expect.any(AbortSignal));
  expect(screen.getByRole("region", { name: "报错置顶摘要" }).textContent).toContain("左方席 · claude-haiku-5-5");
  const list = screen.getByLabelText("审计对话列表");
  expect(list.querySelectorAll("details")).toHaveLength(3);
  fireEvent.change(screen.getByLabelText("物理席位"), { target: { value: "0" } });
  expect(list.querySelectorAll("details")).toHaveLength(1);
  expect(list.textContent).toContain("deepseek-flash");
  fireEvent.change(screen.getByLabelText("状态"), { target: { value: "errors" } });
  expect(list.querySelectorAll("details")).toHaveLength(0);
  fireEvent.change(screen.getByLabelText("物理席位"), { target: { value: "" } });
  expect(list.querySelectorAll("details")).toHaveLength(1);
  fireEvent.change(screen.getByLabelText("阶段"), { target: { value: "bid" } });
  expect(list.querySelectorAll("details")).toHaveLength(0);
  fireEvent.click(within(screen.getByLabelText("报错置顶摘要")).getByRole("button"));
  await waitFor(() => expect(document.querySelector<HTMLDetailsElement>("#audit-call-2 details")?.open).toBe(true));
  fireEvent.change(screen.getByLabelText("当前对局"), { target: { value: "previous-game" } });
  await waitFor(() => expect(api.calls).toHaveBeenLastCalledWith("previous-game", 0, expect.any(AbortSignal)));
});
it("defaults to latest history when no current game, and opens original reasoning, tools and raw JSON", async () => {
  const clipboard = vi.fn(async () => {}); Object.defineProperty(navigator, "clipboard", { value: { writeText: clipboard }, configurable: true });
  render(<AuditDrawer game={null} running={false} close={() => {}} api={offlineInspection()} />);
  await screen.findByText("本局故障 · 1 条");
  const details = document.querySelector<HTMLDetailsElement>("#audit-call-1 details")!;
  await act(async () => { details.open = true; fireEvent(details, new Event("toggle")); });
  expect(within(details).getByLabelText("模型原生推理").textContent).toContain("先用单张 7 试探");
  expect(details.textContent).toContain('"submit_action"');
  fireEvent.click(within(details).getByText("原始 JSON"));
  expect(within(details).getByLabelText("调用原始 JSON").textContent).toContain('"reasoning_content"');
  fireEvent.click(within(details).getByText("复制 JSON"));
  await waitFor(() => expect(clipboard).toHaveBeenCalledWith(JSON.stringify(exampleCalls[0], null, 2)));
});
it("incrementally polls every two seconds and aborts reads when closed", async () => {
  vi.useFakeTimers(); const api = offlineInspection(); api.calls = vi.fn(api.calls);
  const view = render(<AuditDrawer game="visual-sample" running close={() => {}} api={api} />);
  await act(settled); expect(api.calls).toHaveBeenCalledTimes(1);
  await act(() => vi.advanceTimersByTimeAsync(2000));
  expect(api.calls).toHaveBeenLastCalledWith("visual-sample", 3, expect.any(AbortSignal));
  expect(document.querySelectorAll(".agent-entry")).toHaveLength(3);
  const signal = vi.mocked(api.calls).mock.calls[1]![2];
  view.unmount(); expect(signal.aborted).toBe(true);
  await act(() => vi.advanceTimersByTimeAsync(4000)); expect(api.calls).toHaveBeenCalledTimes(2);
});
it("degrades on 404 with no token input or crash and supports ESC", async () => {
  const close = vi.fn(); const fetcher = vi.fn(async () => json({}, 404));
  render(<AuditDrawer game="a/b ?" running close={close} api={createInspectionApi(fetcher)} />);
  await screen.findByText(/当前服务版本暂未提供/);
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(fetcher.mock.calls.length).toBe(2);
  fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" }); expect(close).toHaveBeenCalledOnce();
});
it("uses only frozen same-origin endpoints, encoded game IDs, CSRF header and no credentials input", async () => {
  const fetcher = vi.fn<typeof fetch>(async (url) => String(url).includes("llm-calls")
    ? json({ items: [], next_after_id: 0, has_more: false }) : String(url).includes("audit/games")
      ? json({ games: [] }) : json({ providers: exampleProviders }));
  const api = createInspectionApi(fetcher); const signal = new AbortController().signal;
  await api.games(signal); await api.calls("a/b ?", 0, signal); await api.providers(signal);
  expect(fetcher.mock.calls.map(([url]) => url)).toEqual(["/api/arena/audit/games?limit=20", "/api/arena/audit/games/a%2Fb%20%3F/llm-calls?after_id=0&limit=100", "/api/arena/providers"]);
  for (const [, init] of fetcher.mock.calls) {
    expect(init?.headers).toEqual({ "X-Arena-Request": "1" });
    expect(init?.credentials).toBe("same-origin"); expect(init?.redirect).toBe("error");
  }
});
it.each(["https://example.com/v1", "http://127.0.0.1:8080/v1", "http://localhost:9000"])("accepts %s", (url) => expect(validBaseUrl(url)).toBe(true));
it.each(["http://example.com", "https://user:pass@example.com", "https://example.com?key=secret", "file:///tmp/x", "not-url"])("rejects %s", (url) => expect(validBaseUrl(url)).toBe(false));

it("renders all current provider models, Base URLs, key state and model IDs in all three seat selectors", async () => {
  render(<ProviderCatalog api={offlineInspection()}><ProviderSettings />
    <SetupControls players={["deepseek", "openai", "claude"]} change={() => {}}
      snapshot={{ status: status(), connection: "ready", busy: false } as never} controller={{} as never} />
  </ProviderCatalog>);
  await screen.findByLabelText("DeepSeek模型名称");
  for (const p of exampleProviders) {
    expect(screen.getByLabelText(`${p.label}模型名称`)).toHaveProperty("value", p.model_id);
    expect(screen.getByLabelText(`${p.label} Base URL`)).toHaveProperty("value", p.base_url);
  }
  expect(screen.getAllByText("已配置 Key")).toHaveLength(3);
  expect(screen.getByText("未配置 Key")).toBeTruthy();
  for (const name of ["地主选手", "农民甲选手", "农民乙选手"])
    expect(screen.getByLabelText(name).textContent).toContain("Codex / OpenAI · gpt-6-luna");
});
it.each([false, true])("submits arbitrary custom model and URL, optional key %s, clears key after save and updates model labels", async (withKey) => {
  const api = offlineInspection();
  api.saveProviders = vi.fn(async (inputs: ProviderInput[]) => exampleProviders.map((p) => {
    const input = inputs.find((item) => item.kind === p.kind);
    return input ? { ...p, model_id: input.model_id, base_url: input.base_url } : p;
  }));
  render(<ProviderCatalog api={api}><ProviderSettings /><SetupControls players={["openai", "openai", "openai"]} change={() => {}}
    snapshot={{ status: status(), connection: "ready", busy: false } as never} controller={{} as never} /></ProviderCatalog>);
  await screen.findByLabelText("Codex / OpenAI模型名称");
  fireEvent.change(screen.getByLabelText("Codex / OpenAI模型名称"), { target: { value: "my-custom-model" } });
  fireEvent.change(screen.getByLabelText("Codex / OpenAI Base URL"), { target: { value: "https://gateway.example/v1" } });
  if (withKey) fireEvent.change(screen.getByLabelText("Codex / OpenAI替换 API Key"), { target: { value: "test-replacement" } });
  fireEvent.click(screen.getByText("保存模型与接口配置"));
  await screen.findByText("已保存，将于下一局生效");
  expect(api.saveProviders).toHaveBeenCalledTimes(1);
  const inputs = vi.mocked(api.saveProviders).mock.calls[0]![0];
  expect(inputs).toEqual([{ kind: "openai", model_id: "my-custom-model", base_url: "https://gateway.example/v1", ...(withKey ? { api_key: "test-replacement" } : {}) }]);
  expect(screen.getByLabelText("Codex / OpenAI替换 API Key")).toHaveProperty("value", "");
  expect(screen.getByLabelText("地主选手").textContent).toContain("my-custom-model");
});
it("shows Chinese 422 errors, preserves editable drafts, omits key on blank retry and never echoes server key data", async () => {
  let saves = 0;
  const fetcher = vi.fn<typeof fetch>(async (_url, init) => {
    if (init?.method === "POST" && ++saves === 1) return json({ detail: [{ input: "private-key", msg: "unsafe upstream" }] }, 422);
    return json({ providers: exampleProviders });
  });
  render(<ProviderCatalog api={createInspectionApi(fetcher)}><ProviderSettings /></ProviderCatalog>);
  await screen.findByLabelText("DeepSeek模型名称");
  fireEvent.change(screen.getByLabelText("DeepSeek模型名称"), { target: { value: "invalid-model" } });
  fireEvent.click(screen.getByText("保存模型与接口配置"));
  await screen.findByRole("alert"); expect(screen.getByRole("alert").textContent).toContain("配置校验失败");
  expect(document.body.textContent).not.toContain("private-key");
  fireEvent.change(screen.getByLabelText("DeepSeek模型名称"), { target: { value: "corrected-model" } });
  fireEvent.click(screen.getByText("保存模型与接口配置"));
  await screen.findByText("已保存，将于下一局生效"); expect(saves).toBe(2);
  const input = JSON.parse(fetcher.mock.calls.filter(([, init]) => init?.method === "POST")[1]![1]!.body as string);
  expect(input.providers[0].model_id).toBe("corrected-model");
});
it("handles optional provider 404 and lets users retry loading", async () => {
  const api = offlineInspection(); api.providers = vi.fn().mockRejectedValueOnce(new InspectionError("当前服务版本暂未提供此功能", 404)).mockResolvedValue(exampleProviders);
  render(<ProviderCatalog api={api}><ProviderSettings /></ProviderCatalog>);
  await screen.findByText(/当前服务版本暂未提供/);
  fireEvent.click(screen.getByText("重试加载配置"));
  await screen.findByLabelText("DeepSeek模型名称");
});
it.each(["classic", "happy"] as const)("keeps %s errors on table without modal or blur, exposes audit and explicit budget setup", async (mode) => {
  const stop = vi.fn();
  const audio = { snapshot: { mode: "muted", issue: null }, enable: async () => {}, mute: () => {} } as AudioControl;
  render(<ProviderCatalog api={offlineInspection()}><HappyLayout mode={mode} game="visual-sample" connected
    audio={audio} limited lineup="DeepSeek" settings={<div>设置内容</div>} fault="接口连接超时" budgetLocked stop={stop} inspection={offlineInspection()}>
    <div>牌桌仍可见</div></HappyLayout></ProviderCatalog>);
  const settings = screen.getByRole("button", { name: "☷ 选手与设置" });
  expect(settings.getAttribute("aria-expanded")).toBe("false");
  expect(document.querySelector<HTMLElement>(".happy-drawer-shade")?.hidden).toBe(true);
  expect(screen.getByLabelText("对局故障提示").textContent).toContain("接口连接超时");
  fireEvent.click(screen.getByText("停止对局")); expect(stop).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByText("查看报错日志")); await screen.findByText("本局故障 · 1 条");
  fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" }); expect(screen.queryByRole("dialog")).toBeNull();
  fireEvent.click(screen.getByText("去调预算")); expect(settings.getAttribute("aria-expanded")).toBe("true");
});
