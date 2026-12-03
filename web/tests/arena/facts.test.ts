/** Existing public show prefixes prove same-revision facts and prefix integrity. */
import { describe, expect, it } from "vitest";
import { acceptLive } from "../../src/arena/view/facts";
import { live } from "./test-support";

describe("Arena fact acceptance", () => {
  it("accepts a larger seq at the same rev and retains committed overlays", () => {
    const first = acceptLive(live("3"), null);
    const next = acceptLive(live("5"), first);
    expect(next.seq).toBe(4);
    expect(next.timeline?.rev).toBe(first.timeline?.rev);
    expect(next.timeline?.clips.some((clip) => clip.id === "e4:subtitle")).toBe(true);
    expect(Object.isFrozen(next.timeline?.clips)).toBe(true);
  });
  it("refreshes same-seq metrics and preserves timeline identity", () => {
    const first = acceptLive(live(), null);
    const incoming = live("3", {
      calls: 9,
      status: "paused",
      cost_usd: "0.0032",
      thinking_seat: null,
      error: "暂停",
    });
    incoming.timeline!.duration_ms = 999;
    const next = acceptLive(incoming, first);
    expect(next.timeline).toBe(first.timeline);
    expect(next.calls).toBe(9);
    expect(next.status).toBe("paused");
    expect(next.cost_usd).toBe("0.0032");
    expect(next.error).toBe("暂停");
    expect(next.thinking_seat).toBeNull();
  });
  it("revalidates a new rev without losing immutable card facts", () => {
    const first = acceptLive(live(), null);
    const incoming = live();
    incoming.timeline!.rev = 2;
    incoming.timeline!.seats[0].display_name = "新名称";
    const next = acceptLive(incoming, first);
    expect(next.timeline?.rev).toBe(2);
    expect(next.timeline).not.toBe(first.timeline);
    incoming.timeline!.clips[0].event_seq = 999;
    expect(() => acceptLive(incoming, first)).toThrow("校验失败");
  });
  it("rejects stale seq/rev, wrong games and missing established timelines", () => {
    const first = acceptLive(live("5"), null);
    expect(() => acceptLive(live("3"), first)).toThrow("落后");
    expect(() => acceptLive(live("5", { game_id: "other" }), first)).toThrow("不匹配");
    expect(() => acceptLive(live("5", { timeline: null }), first)).toThrow("保留");
    const newer = live("5");
    newer.timeline!.rev = 2;
    const next = acceptLive(newer, first);
    expect(() => acceptLive(live("5"), next)).toThrow("版本");
  });
  it("rejects history rewriting or omitted positive-duration card facts", () => {
    const first = live("3");
    first.state.history = [{ move: "3" }];
    const next = live("5");
    next.state.history = [{ move: "4" }];
    expect(() => acceptLive(next, first)).toThrow("出牌记录");
    next.state.history = [{ move: "3" }];
    const overlay = next.timeline!.clips.find((clip) => clip.id === "e2:overlay");
    if (overlay?.track !== "overlay") throw new Error("Missing overlay");
    overlay.payload.hands["0"] = "";
    expect(() => acceptLive(next, first)).toThrow("校验失败");
  });
  it("accepts empty and zero-duration prefixes without fabrication", () => {
    expect(
      acceptLive(live("1", { timeline: null, status: "idle" }), null).timeline,
    ).toBeNull();
    const first = acceptLive(live("1"), null);
    expect(acceptLive(live("2"), first).timeline?.duration_ms).toBe(0);
    expect(acceptLive(live("3"), first).seq).toBe(2);
  });
});
