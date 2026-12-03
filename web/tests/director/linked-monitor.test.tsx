import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { DirectorPage } from "../../src/pages/DirectorPage";
import { log, page } from "./agent-log-test-support";
import type { AgentLogReader } from "../../src/audit/agent-logs/agent-logs";
import { sample, TestAdapter } from "./test-support";

afterEach(() => window.history.replaceState(null, "", "/"));
it("switches monitoring immediately when selecting a new game after loading one", async () => {
  const read = vi.fn<AgentLogReader>(async () => page([log()]));
  const adapter = Object.assign(new TestAdapter(), { agentLogs: read });
  adapter.games.mockResolvedValue([
    { id: sample.timeline.game_id, status: "FINISHED" },
    { id: "g_second", status: "PLAYING" },
  ]);
  render(<DirectorPage adapter={adapter} />);
  await screen.findByRole("option", { name: /g_second/ });
  fireEvent.change(screen.getByLabelText("对局"), { target: { value: sample.timeline.game_id } });
  fireEvent.click(screen.getByRole("button", { name: "载入对局" }));
  await screen.findByText(`${sample.timeline.game_id} / rev 1`);
  const signal = read.mock.calls.at(-1)![3];
  fireEvent.change(screen.getByLabelText("对局"), { target: { value: "g_second" } });
  await waitFor(() => expect(read.mock.calls.at(-1)![0]).toBe("g_second"));
  expect(signal.aborted).toBe(true);
  expect(adapter.timeline).toHaveBeenCalledTimes(1);
});
it("loads a linked classic game and automatically reads authenticated dialogue", async () => {
  window.history.replaceState(null, "", `/director?game_id=${sample.timeline.game_id}`);
  const read = vi.fn(async () => page([log()]));
  const adapter = Object.assign(new TestAdapter(), { agentLogs: read });
  render(<DirectorPage adapter={adapter} />);
  await screen.findByText(`${sample.timeline.game_id} / rev 1`);
  await screen.findByText(/actor-zero/);
  expect(read).toHaveBeenCalledWith(sample.timeline.game_id,
    { seat: "", phase: "", onlyErrors: false }, 0, expect.any(AbortSignal));
});
it("reads a linked bid-only game even before it appears in the canonical game list", async () => {
  window.history.replaceState(null, "", "/director?game_id=showmatch-pending");
  const read = vi.fn(async () => page([log()]));
  const adapter = Object.assign(new TestAdapter(), { agentLogs: read });
  render(<DirectorPage adapter={adapter} />);
  await screen.findByText(/actor-zero/);
  await waitFor(() => expect(read).toHaveBeenCalledWith("showmatch-pending",
    expect.any(Object), 0, expect.any(AbortSignal)));
  expect(adapter.timeline).not.toHaveBeenCalled();
});
