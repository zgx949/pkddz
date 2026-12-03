import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AgentLogPanel } from "../../src/audit/agent-logs/AgentLogPanel";
import type { AgentLogReader } from "../../src/audit/agent-logs/agent-logs";
import { log, matching, page, playLog } from "./agent-log-test-support";
import { deferred } from "./test-support";

beforeEach(() => vi.useFakeTimers());
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });
async function settle() { await act(async () => { await Promise.resolve(); }); }
async function expand() {
  document.querySelectorAll<HTMLDetailsElement>(".agent-entry").forEach((entry) => {
    entry.open = true;
    fireEvent(entry, new Event("toggle"));
  });
  await settle();
}
function reader() {
  return vi.fn<AgentLogReader>(async (_game, filters, after) => {
    const items = matching([log(), playLog()], filters).filter((item) => item.id > after);
    return { ...page(items), next_after_id: Math.max(after, ...items.map((item) => item.id)) };
  });
}
describe("Agent input/output monitoring", () => {
  it("renders bid/play bubbles, tool arguments, highlighted errors, raw JSON and copying", async () => {
    const writeText = vi.fn(async (_text: string) => {});
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    const view = render(<AgentLogPanel game="g" reader={reader()} />);
    await settle();
    expect(view.container.querySelectorAll(".agent-entry-body")).toHaveLength(0);
    await expand();
    expect(screen.getAllByText("system instruction")[0]).toBeDefined();
    expect(screen.getAllByText("please bid")[0]).toBeDefined();
    expect(screen.getAllByText("rules result")[0]).toBeDefined();
    expect(screen.getByText("submit_bid")).toBeDefined();
    expect(screen.getByText("submit_action")).toBeDefined();
    expect(screen.getByText(/"move": "3333"/)).toBeDefined();
    expect(screen.getByText(/"reason": "strong"/)).toBeDefined();
    expect(view.container.querySelectorAll(".agent-entry-error")).toHaveLength(1);
    expect(screen.getByRole("region", { name: "错误详情" })).toBeDefined();
    const entry = within(view.container.querySelector(".agent-entry") as HTMLElement);
    fireEvent.click(entry.getByText("原始 JSON"));
    expect(entry.getByLabelText("调用原始 JSON").textContent).toContain('"raw"');
    fireEvent.click(entry.getByText("复制 JSON"));
    await settle();
    expect(JSON.parse(writeText.mock.calls[0]![0])).toEqual(log());
    expect(entry.getByText("已复制")).toBeDefined();
    fireEvent.click(entry.getByText("对话视图"));
    expect(entry.getByText("bid output")).toBeDefined();
  });
  it("restarts the cursor with seat/phase/error filters and cancels old requests", async () => {
    const read = reader();
    render(<AgentLogPanel game="g" reader={read} />);
    await settle();
    const oldSignal = read.mock.calls[0]![3];
    fireEvent.change(screen.getByLabelText("监控席位"), { target: { value: "2" } });
    await settle();
    expect(oldSignal.aborted).toBe(true);
    expect(screen.queryByText("bid output")).toBeNull();
    fireEvent.change(screen.getByLabelText("监控阶段"), { target: { value: "play" } });
    fireEvent.click(screen.getByLabelText("仅看报错"));
    await settle();
    expect(read).toHaveBeenLastCalledWith("g", { seat: "2", phase: "play", onlyErrors: true }, 0, expect.any(AbortSignal));
    await expand();
    expect(screen.getByText("play output")).toBeDefined();
  });
  it("polls incrementally every two seconds, aborts game changes and ignores stale responses", async () => {
    const pending = deferred<ReturnType<typeof page>>();
    const read = vi.fn<AgentLogReader>().mockResolvedValueOnce(page([log()])).mockReturnValueOnce(pending.promise)
      .mockResolvedValue({ items: [], next_after_id: 0, has_more: false });
    const view = render(<AgentLogPanel game="g" reader={read} />);
    await settle();
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(read.mock.calls[1]![2]).toBe(1);
    const oldSignal = read.mock.calls[1]![3];
    view.rerender(<AgentLogPanel game="other" reader={read} />);
    await settle();
    expect(oldSignal.aborted).toBe(true);
    await act(async () => pending.resolve(page([playLog()])));
    expect(screen.queryByText("play output")).toBeNull();
    const active = read.mock.calls.at(-1)![3];
    view.unmount();
    expect(active.aborted).toBe(true);
    expect(vi.getTimerCount()).toBe(0);
  });
  it("shows selection, credential, bot and filter empty states", async () => {
    const view = render(<AgentLogPanel game="" />);
    expect(screen.getByText(/选择一局，即可查看/)).toBeDefined();
    view.rerender(<AgentLogPanel game="g" />);
    expect(screen.getByText(/请连接裁判服务/)).toBeDefined();
    view.rerender(<AgentLogPanel game="g" reader={async () => page([])} />);
    await settle();
    expect(screen.getByText(/纯本地 Bot 对局/)).toBeDefined();
  });
  it("handles failures without echoing raw errors and retries", async () => {
    const read = vi.fn<AgentLogReader>().mockRejectedValueOnce(new Error("Bearer private-secret"))
      .mockResolvedValue(page([log()]));
    render(<AgentLogPanel game="g" reader={read} />);
    await settle();
    expect(screen.getByRole("alert").textContent).toContain("正在自动重试");
    expect(screen.queryByText(/private-secret/)).toBeNull();
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    await expand();
    expect(screen.getByText("bid output")).toBeDefined();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
