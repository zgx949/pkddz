import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ProviderCatalog, ProviderSettings } from "../../src/controls/settings/ProviderSettings";
import { createInspectionApi, type ProviderInput } from "../../src/audit/inspection/inspection-api";
import payload from "./fixtures/unconfigured-providers.json";

// This public projection is generated from the real backend and checked by Python.
function settings(deepseekConfigured = true) {
  let current = structuredClone(payload.providers);
  current[0]!.configured = deepseekConfigured;
  const saves: ProviderInput[][] = [];
  const fetcher = vi.fn<typeof fetch>(async (_url, init) => {
    if (init?.method === "POST") {
      const inputs = JSON.parse(String(init.body)).providers as ProviderInput[];
      saves.push(inputs);
      current = current.map((p) => {
        const input = inputs.find((item) => item.kind === p.kind);
        return input ? { ...p, model_id: input.model_id, base_url: input.base_url,
          configured: p.configured || !!input.api_key } : p;
      });
    }
    return new Response(JSON.stringify({ providers: current }), { status: 200 });
  });
  render(<ProviderCatalog api={createInspectionApi(fetcher)}><ProviderSettings /></ProviderCatalog>);
  return saves;
}
function edit(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}
function save() { fireEvent.click(screen.getByText("保存模型与接口配置")); }

it.each([true, false])("saves only a DeepSeek edit with empty optional gateways (DeepSeek configured: %s)", async (configured) => {
  const saves = settings(configured);
  await screen.findByLabelText("DeepSeek模型名称");
  edit("DeepSeek模型名称", " deepseek-reasoner ");
  save();
  await screen.findByText("已保存，将于下一局生效");
  expect(screen.queryByRole("alert")).toBeNull();
  expect(saves).toEqual([[{ kind: "deepseek", model_id: "deepseek-reasoner", base_url: "https://api.deepseek.com" }]]);
  for (const label of ["Codex / OpenAI", "Claude", "Gemini"]) {
    expect(screen.getByLabelText(`${label} Base URL`)).toHaveProperty("value", "");
    expect(screen.getByLabelText(`${label} Base URL`).getAttribute("aria-invalid")).toBe("false");
  }
});

it("configures only one gateway while keeping the other empty gateways and DeepSeek untouched", async () => {
  const saves = settings();
  await screen.findByLabelText("Codex / OpenAI Base URL");
  edit("Codex / OpenAI Base URL", " https://openai.unit.example ");
  edit("Codex / OpenAI替换 API Key", "synthetic-openai-write-only");
  save();
  await screen.findByText("已保存，将于下一局生效");
  expect(saves).toEqual([[{ kind: "openai", model_id: "gpt-6-luna", base_url: "https://openai.unit.example", api_key: "synthetic-openai-write-only" }]]);
  expect(screen.getByLabelText("Codex / OpenAI替换 API Key")).toHaveProperty("value", "");
  expect(screen.getByLabelText("DeepSeek模型名称")).toHaveProperty("value", "deepseek-flash");
  expect(screen.getAllByText("未配置 Key")).toHaveLength(2);
  expect(screen.getByLabelText("Claude Base URL")).toHaveProperty("value", "");
  expect(screen.getByLabelText("Gemini Base URL")).toHaveProperty("value", "");
});

it.each([
  ["Codex / OpenAI替换 API Key", "synthetic-openai-write-only"],
  ["Codex / OpenAI模型名称", "custom-openai-model"],
])("rejects an edited empty gateway when only %s is supplied", async (label, value) => {
  const saves = settings();
  await screen.findByLabelText(label);
  edit(label, value);
  save();
  expect(screen.getByRole("alert").textContent).toContain("API 地址须为");
  expect(saves).toEqual([]);
  expect(screen.getByLabelText(label)).toHaveProperty("value", value);
  expect(screen.getByLabelText("Codex / OpenAI Base URL").getAttribute("aria-invalid")).toBe("true");
});

it.each([
  ["DeepSeek Base URL", ""],
  ["DeepSeek Base URL", "http://public.example"],
  ["DeepSeek Base URL", "https://user:private@unit.example"],
  ["Codex / OpenAI Base URL", "not-a-url"],
])("rejects actual invalid URL edits to %s: %s", async (label, value) => {
  const saves = settings();
  await screen.findByLabelText(label);
  edit(label, value);
  save();
  expect(screen.getByRole("alert").textContent).toContain("API 地址须为");
  expect(saves).toEqual([]);
});

it("does not send an empty update when all providers are untouched", async () => {
  const saves = settings();
  await screen.findByLabelText("DeepSeek模型名称");
  save();
  expect(screen.getByRole("status").textContent).toBe("配置未改变");
  expect(screen.queryByRole("alert")).toBeNull();
  expect(saves).toEqual([]);
});
