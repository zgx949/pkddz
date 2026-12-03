/** Public apply_overrides output: zero thinking merges an intermediate overlay. */
import { describe, expect, it } from "vitest";
import revisions from "./fixtures/zero-think.json";
import { decodeLive } from "../../src/arena/session/decode";
import { acceptLive, ArenaFacts } from "../../src/arena/view/facts";
import { isStageTimeline } from "../../src/table/overlay/contracts";

function revision(index: number) {
  const value = revisions[index]!;
  return decodeLive(structuredClone(value), value.game_id);
}
describe("fact integrity across legitimate show re-timing", () => {
  it("accepts original rev1, zero-think rev2 and restored rev3 projections", () => {
    const first = acceptLive(revision(0), null);
    const zero = revision(1);
    expect(isStageTimeline(zero.timeline)).toBe(true);
    expect(zero.timeline?.clips.some((clip) => clip.id === "e2:overlay")).toBe(false);
    const second = acceptLive(zero, first);
    expect(second.timeline?.rev).toBe(2);
    expect(acceptLive(revision(2), second).timeline?.rev).toBe(3);
  });
  it("still rejects a changed common card/turn payload at a higher revision", () => {
    const first = acceptLive(revision(0), null);
    const bad = revision(1);
    const overlay = bad.timeline!.clips.find((clip) => clip.id === "e5:overlay");
    if (overlay?.track !== "overlay") throw new Error("Missing public overlay");
    overlay.payload.seat = 2;
    expect(isStageTimeline(bad.timeline)).toBe(true);
    expect(() => acceptLive(bad, first)).toThrow("事实发生矛盾");
  });
  it("rejects rewritten same-seq hand ownership and immutable history", () => {
    const first = acceptLive(revision(0), null);
    const bad = revision(1);
    bad.state.hands = { "0": [1], "1": [], "2": [] };
    expect(() => acceptLive(bad, first)).toThrow("手牌或牌权");
    const history = revision(1);
    history.state.history = [];
    expect(() => acceptLive(history, first)).toThrow("出牌记录");
    const turn = revision(1);
    turn.state.turn_id = 99;
    expect(() => acceptLive(turn, first)).toThrow("手牌或牌权");
  });
  it("remembers a merged-away payload and rejects a corrupted restoration", () => {
    const facts = new ArenaFacts();
    const first = facts.accept(revision(0), null);
    const second = facts.accept(revision(1), first);
    const restored = revision(2);
    const overlay = restored.timeline!.clips.find((clip) => clip.id === "e2:overlay");
    if (overlay?.track !== "overlay") throw new Error("Missing restored overlay");
    overlay.payload.seat = 2;
    expect(isStageTimeline(restored.timeline)).toBe(true);
    expect(() => facts.accept(restored, second)).toThrow("事实发生矛盾");
  });
});
