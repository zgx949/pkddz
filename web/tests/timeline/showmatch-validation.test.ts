import { expect, it } from "vitest";
import { isShowmatchTimeline } from "../../src/timeline/showmatch-validation";
import { bidTimeline, fullTimeline } from "./showmatch-test-support";
it.each(["map", "roster", "game", "duration", "gap", "initial", "rank",
  "count", "bottom", "multiplier", "unsafe", "bool"])("rejects %s", (damage) => {
  const timeline = fullTimeline();
  const bid = timeline.segments[0];
  const play = timeline.segments[1];
  if (bid?.kind !== "bid" || play?.kind !== "play") throw new Error("Bad sample");
  const clip = bid.clips.find((item) => item.track === "bid.overlay")!;
  if (clip.track !== "bid.overlay") throw new Error("Bad sample overlay");
  if (damage === "map") play.engine_to_physical = [0, 0, 2];
  if (damage === "roster") timeline.roster.reverse();
  if (damage === "game") play.timeline.game_id = "different";
  if (damage === "duration") play.duration_ms++;
  if (damage === "gap") bid.clips[0]!.start_ms++;
  if (damage === "initial") bid.clips = [];
  if (damage === "rank") clip.payload.hands[0] = "Z";
  if (damage === "count") clip.payload.cards_left[0]++;
  if (damage === "bottom") clip.payload.bottom_cards = "345";
  if (damage === "multiplier") clip.payload.bid_multiplier = 7;
  if (damage === "unsafe") clip.source.seq = Number.MAX_SAFE_INTEGER + 1;
  if (damage === "bool") Object.assign(clip.source, { seq: true });
  expect(isShowmatchTimeline(timeline)).toBe(false);
});
it("accepts real bid-only and dual-stage samples", () => {
  expect(isShowmatchTimeline(bidTimeline())).toBe(true);
  expect(isShowmatchTimeline(fullTimeline())).toBe(true);
});
it("rejects missing publication discriminators and unexpected data", () => {
  for (const field of ["format", "mode_id"] as const) {
    const raw = { ...bidTimeline() };
    Reflect.deleteProperty(raw, field);
    expect(isShowmatchTimeline(raw)).toBe(false);
  }
  expect(isShowmatchTimeline({ ...bidTimeline(), seed: "hidden" })).toBe(false);
});
