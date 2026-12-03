import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { useState } from "react";
import { BudgetSettings } from "../../src/controls/arena/BudgetSettings";
import { createArenaApi } from "../../src/api/arena/api";
import { status, json } from "./test-support";
import type { ArenaApi } from "../../src/arena/session/types";
function Harness({ api }: { api: ArenaApi }) {
  const [current, setCurrent] = useState(status());
  return <><p>每局 ${current.game_cap_usd} · 总计 ${current.total_cap_usd}</p>
    <BudgetSettings status={current} save={async (input, signal) => {
      const next = await api.budget(input, signal); setCurrent(next); return next;
    }} /></>;
}
it("submits a preset to the guarded endpoint and immediately refreshes caps", async () => {
  const fetcher = vi.fn(async () => json(status({ game_cap_usd: "10", total_cap_usd: "100" })));
  render(<Harness api={createArenaApi(fetcher)} />);
  fireEvent.click(screen.getByText("调预算"));
  fireEvent.click(screen.getByText("$10 / $100"));
  fireEvent.click(screen.getByText("保存生效"));
  await waitFor(() => expect(screen.getByText("预算已保存，当前局与新局立即生效")).toBeTruthy());
  expect(screen.getByText("每局 $10 · 总计 $100")).toBeTruthy();
  expect(fetcher).toHaveBeenCalledOnce();
  const [path, init] = fetcher.mock.calls[0]! as unknown as [string, RequestInit];
  expect(path).toBe("/api/arena/budget");
  expect(init.method).toBe("POST");
  expect(init.headers).toEqual({ "Content-Type": "application/json", "X-Arena-Request": "1" });
  expect(JSON.parse(init.body as string)).toEqual({ game_cap_usd: "10", total_cap_usd: "100" });
});
it("submits custom caps and shows server validation errors", async () => {
  const fetcher = vi.fn(async () => json({ detail: "invalid" }, 422));
  render(<Harness api={createArenaApi(fetcher)} />);
  fireEvent.click(screen.getByText("调预算"));
  fireEvent.change(screen.getByLabelText("每局上限 (USD)"), { target: { value: "12.5" } });
  fireEvent.change(screen.getByLabelText("总上限 (USD)"), { target: { value: "125" } });
  fireEvent.click(screen.getByText("保存生效"));
  await waitFor(() => expect(screen.getByText(/预算或请求无效/)).toBeTruthy());
  expect(fetcher).toHaveBeenCalledOnce();
  const [, init] = fetcher.mock.calls[0]! as unknown as [string, RequestInit];
  expect(JSON.parse(init.body as string)).toEqual({ game_cap_usd: "12.5", total_cap_usd: "125" });
});
it("rejects a total below the game cap before sending", async () => {
  const api = createArenaApi(vi.fn());
  const save = vi.spyOn(api, "budget");
  render(<Harness api={api} />);
  fireEvent.click(screen.getByText("调预算"));
  fireEvent.change(screen.getByLabelText("每局上限 (USD)"), { target: { value: "10" } });
  fireEvent.change(screen.getByLabelText("总上限 (USD)"), { target: { value: "2" } });
  fireEvent.click(screen.getByText("保存生效"));
  expect(screen.getByText(/总上限须不少于每局/)).toBeTruthy();
  expect(save).not.toHaveBeenCalled();
});
