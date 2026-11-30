import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { DirectorPage } from "./DirectorPage";
import { log, page } from "./agent-log-test-support";
import { sample, TestAdapter } from "./test-support";

afterEach(() => window.history.replaceState(null, "", "/"));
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
