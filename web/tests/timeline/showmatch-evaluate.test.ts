import { expect, it } from "vitest";
import { evaluateShowmatch } from "../../src/timeline/showmatch-evaluate";
import { actions, bidTimeline, fullTimeline } from "./showmatch-test-support";
import { showmatch_stopped, showmatch_prepared } from "../../src/shared/contract-samples";
it("selects the play boundary and retains local/global clocks", () => {
  const timeline = fullTimeline();
  const start = timeline.segments[1]!.start_ms!;
  expect(evaluateShowmatch(timeline, start - .01).kind).toBe("bid");
  for (const offset of [0, .01, 100, 800]) {
    const state = evaluateShowmatch(timeline, start + offset);
    expect(state.kind).toBe("play");
    expect(state.localTimeMs).toBeCloseTo(offset, 9);
    expect(state.timeMs).toBe(start + offset);
  }
});
it.each([-.01, 0, 300, 599.99, 600, 600.01])(
  "uses a left-closed right-open 600ms action window at %s", (offset) => {
    const timeline = bidTimeline();
    const action = actions(timeline)[0]!;
    const state = evaluateShowmatch(timeline, action.start_ms + offset);
    if (state.kind !== "bid") throw new Error("Wrong segment");
    expect(state.actions.some((item) => item.clip.id === action.id))
      .toBe(offset >= 0 && offset < 600);
  });
it("keeps lock at 17, reveals bottom, then canonical play supplies 20", () => {
  const timeline = fullTimeline();
  const bid = evaluateShowmatch(timeline, 4600);
  if (bid.kind !== "bid") throw new Error("Expected lock");
  expect(bid.overlay.bottom_cards).toHaveLength(3);
  expect(bid.overlay.cards_left).toEqual([17, 17, 17]);
  const play = evaluateShowmatch(timeline, 5200);
  if (play.kind !== "play") throw new Error("Expected play");
  expect(play.state.overlay.cards_left[play.state.overlay.landlord_seat]).toBe(20);
});
it("clamps finite time and retains the final bid-only snapshot", () => {
  const timeline = bidTimeline();
  expect(evaluateShowmatch(timeline, -5).timeMs).toBe(0);
  expect(evaluateShowmatch(timeline, 1e6).timeMs).toBe(timeline.duration_ms);
  const final = evaluateShowmatch(timeline, timeline.duration_ms);
  expect(final.kind).toBe("bid");
  if (final.kind === "bid") expect(final.overlay.status).toBe("LOCKED");
});
it.each([NaN, Infinity, -Infinity, Number.MAX_SAFE_INTEGER + 1])(
  "rejects unsafe seek %s", (time) => {
    expect(() => evaluateShowmatch(bidTimeline(), time)).toThrow(RangeError);
  });
it("is deterministic and does not freeze or mutate its input", () => {
  const timeline = fullTimeline();
  const original = JSON.stringify(timeline);
  const forward = evaluateShowmatch(timeline, 1200);
  evaluateShowmatch(timeline, 10000);
  expect(evaluateShowmatch(timeline, 1200)).toEqual(forward);
  expect(JSON.stringify(timeline)).toBe(original);
  expect(Object.isFrozen(timeline)).toBe(false);
  expect(Object.isFrozen(forward)).toBe(true);
});
it("keeps Prepared bid-only and stops after three all-no-call deals", () => {
  expect(evaluateShowmatch(showmatch_prepared, 5200).kind).toBe("bid");
  const timeline = structuredClone(showmatch_stopped);
  const bid = timeline.segments[0];
  if (bid.kind !== "bid") throw new Error("Missing bid");
  for (const clip of bid.clips) {
    const state = evaluateShowmatch(timeline, clip.start_ms);
    if (state.kind !== "bid") throw new Error("Wrong segment");
    expect(state.overlay.bottom_cards).toBeNull();
    expect(state.overlay.landlord_physical_seat).toBeNull();
    expect(state.recent.every((item) => item.attempt === state.overlay.deal_attempt))
      .toBe(true);
  }
  const end = evaluateShowmatch(timeline, timeline.duration_ms);
  if (end.kind !== "bid") throw new Error("Wrong segment");
  expect(end.overlay.status).toBe("STOPPED");
  expect(end.overlay.deal_attempt).toBe(2);
  expect(end.actions).toHaveLength(0);
});
