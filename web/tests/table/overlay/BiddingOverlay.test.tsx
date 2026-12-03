import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { evaluateShowmatch } from "../../../src/timeline/showmatch-evaluate";
import { bidTimeline } from "../../timeline/showmatch-test-support";
import { BiddingOverlay } from "../../../src/table/bidding/BiddingOverlay";
it.each([0, 200, 1100, 2000, 2900, 3800, 4600])(
  "shows only the selected bid snapshot at %s", (time) => {
    const timeline = bidTimeline();
    const state = evaluateShowmatch(timeline, time);
    if (state.kind !== "bid") throw new Error("Wrong segment");
    const result = render(<BiddingOverlay state={state}
      durationMs={timeline.duration_ms} />);
    expect(result.container.querySelectorAll(".hud-seat")).toHaveLength(3);
    expect(screen.getByLabelText(`叫抢倍数 ×${state.overlay.bid_multiplier}`))
      .toBeTruthy();
    const bubbles = result.container.querySelectorAll(".bid-bubble[data-active=true]");
    expect(bubbles.length).toBe(state.actions.length);
    expect(result.container.textContent).not.toContain("120");
  });
it("reveals bottom and a single landlord only after lock", () => {
  const timeline = bidTimeline();
  const before = evaluateShowmatch(timeline, 4300);
  const after = evaluateShowmatch(timeline, 4600);
  if (before.kind !== "bid" || after.kind !== "bid") throw new Error("Wrong segment");
  const result = render(<BiddingOverlay state={before} durationMs={5200} />);
  expect(result.container.querySelectorAll(".is-landlord")).toHaveLength(0);
  expect(result.container.querySelectorAll(".hud-bottom .hud-backs span"))
    .toHaveLength(3);
  result.rerender(<BiddingOverlay state={after} durationMs={5200} />);
  expect(result.container.querySelectorAll(".is-landlord")).toHaveLength(1);
  expect(result.container.querySelectorAll(".hud-bottom .hud-backs span"))
    .toHaveLength(0);
  expect(result.container.textContent).toContain("成为地主");
});
