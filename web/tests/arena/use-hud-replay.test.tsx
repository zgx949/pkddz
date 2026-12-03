/** Real playback controls must not refund the same authoritative budget snapshot. */
import { act, renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Clip } from "../../src/shared/types";
import { TestClock } from "../table/overlay/test-support";
import { hudFixture } from "./hud-facts.test-support";
import { ArenaPlayback } from "../../src/arena/view/playback";
import { useHud } from "../../src/arena/view/use-hud";

function nonemptyClips(clips: Clip[]): [Clip, ...Clip[]] {
  const [first, ...rest] = clips;
  if (!first) throw new Error("Expected a nonempty playback fixture");
  return [first, ...rest];
}
function fixture() {
  const { fixture: source, live } = hudFixture();
  const timeline = structuredClone(source.timeline);
  timeline.clips = nonemptyClips(timeline.clips.filter((clip) => clip.event_seq <= 8));
  timeline.duration_ms = 11598;
  let now = 0;
  const playback = new ArenaPlayback(() => now);
  playback.accept(timeline);
  for (let step = 0; step < 5; step += 1) {
    now += 1000;
    playback.tick();
  }
  live.timeline = timeline;
  live.seq = 8;
  live.state.turn_id = 4;
  const clock = new TestClock();
  const view = playback.getSnapshot();
  expect(view.time).toBe(11598);
  expect(view.state?.overlay.turn_id).toBe(4);
  expect(view.state?.overlay.seat).toBe(0);
  const hook = renderHook((p) => useHud(p.view, p.live,
    { clock: p.clock }), { initialProps: { view, live, clock } });
  return { hook, playback, clock, live, timeline };
}
describe("replay holds one current budget anchor", () => {
  it("keeps consumed time and max through two actual toggle/follow round trips", () => {
    const { hook, playback, clock, live } = fixture();
    act(() => clock.advance(2000));
    expect(hook.result.current.turnTimer?.remainingMs).toBe(10000);
    for (const expected of [10000, 9000]) {
      playback.toggle();
      hook.rerender({ view: playback.getSnapshot(), live, clock });
      expect(hook.result.current.turnTimer).toBeNull();
      expect(clock.frames.size).toBe(0);
      act(() => clock.advance(30000));
      playback.follow();
      hook.rerender({ view: playback.getSnapshot(), live, clock });
      expect(hook.result.current.turnTimer?.remainingMs).toBe(expected);
      expect(hook.result.current.turnTimer?.maxMs).toBe(12000);
      expect(clock.frames.size).toBe(1);
      act(() => clock.advance(1000));
    }
    hook.unmount();
    expect(clock.frames.size).toBe(0);
  });
  it.each([11598, 10798, 0, 1800])("seek(%s) hides and freezes until actual follow",
    (time) => {
    const { hook, playback, clock, live } = fixture();
    act(() => clock.advance(3000));
    playback.seek(time);
    hook.rerender({ view: playback.getSnapshot(), live, clock });
    expect(playback.getSnapshot().mode).toBe("replay");
    expect(hook.result.current.turnTimer).toBeNull();
    expect(clock.frames.size).toBe(0);
    act(() => clock.advance(5000));
    playback.follow();
    hook.rerender({ view: playback.getSnapshot(), live, clock });
    expect(hook.result.current.turnTimer?.remainingMs).toBe(9000);
    expect(hook.result.current.turnTimer?.maxMs).toBe(12000);
    hook.unmount();
    expect(clock.frames.size).toBe(0);
  });
  it("retains the earlier maximum after authoritative budget refresh and replay",
    () => {
    const { hook, playback, clock, live } = fixture();
    const fresh = structuredClone(live);
    fresh.seq += 1;
    fresh.state.budget!.time_left_ms = 7000;
    hook.rerender({ view: playback.getSnapshot(), live: fresh, clock });
    act(() => clock.advance(3000));
    expect(hook.result.current.turnTimer?.remainingMs).toBe(4000);
    playback.toggle();
    hook.rerender({ view: playback.getSnapshot(), live: fresh, clock });
    act(() => clock.advance(1000));
    playback.follow();
    hook.rerender({ view: playback.getSnapshot(), live: fresh, clock });
    expect(hook.result.current.turnTimer?.remainingMs).toBe(4000);
    expect(hook.result.current.turnTimer?.maxMs).toBe(12000);
    hook.unmount();
  });
  it.each(["seq", "budget", "turn", "game"])(
    "accepts a new authoritative %s while replay stays hidden", (kind) => {
      const { hook, playback, clock, live, timeline } = fixture();
      act(() => clock.advance(2000));
      playback.toggle();
      hook.rerender({ view: playback.getSnapshot(), live, clock });
      const fresh = structuredClone(live);
      const next = structuredClone(timeline);
      fresh.state.budget!.time_left_ms = 7000;
      if (kind === "seq") fresh.seq += 1;
      if (kind === "turn") fresh.state.turn_id = 5;
      if (kind === "game") {
        fresh.game_id = "next-game";
        fresh.state.game_id = "next-game";
        next.game_id = "next-game";
      }
      if (kind === "turn") {
        next.clips = nonemptyClips(next.clips.map((clip) => {
          if (clip.track !== "overlay" || clip.payload.turn_id !== 4) return clip;
          return { ...clip, payload: { ...clip.payload, turn_id: 5 } };
        }));
      }
      let view = playback.getSnapshot();
      if (kind === "game" || kind === "turn") {
        view = { ...view, timeline: next };
      }
      hook.rerender({ view, live: fresh, clock });
      expect(hook.result.current.turnTimer).toBeNull();
      expect(clock.frames.size).toBe(0);
      playback.accept(next);
      playback.follow();
      hook.rerender({ view: playback.getSnapshot(), live: fresh, clock });
      if (kind === "game") {
        playback.seek(10798);
        playback.follow();
        hook.rerender({ view: playback.getSnapshot(), live: fresh, clock });
      }
      expect(hook.result.current.turnTimer?.remainingMs).toBe(7000);
      let maximum = 12000;
      if (kind === "game" || kind === "turn") maximum = 7000;
      expect(hook.result.current.turnTimer?.maxMs).toBe(maximum);
      hook.unmount();
      expect(clock.frames.size).toBe(0);
    },
  );
  it.each(["no-budget", "no-timeline", "wrong-timeline", "wrong-referee"])(
    "%s clears rather than reviving a saved timer", (kind) => {
      const { hook, playback, clock, live } = fixture();
      act(() => clock.advance(2000));
      playback.toggle();
      hook.rerender({ view: playback.getSnapshot(), live, clock });
      const invalid = structuredClone(live);
      let view = playback.getSnapshot();
      if (kind === "no-budget") invalid.state.budget = null;
      if (kind === "no-timeline") view = { ...view, timeline: null };
      if (kind === "wrong-timeline") view = { ...view,
        timeline: { ...view.timeline!, game_id: "other" } };
      if (kind === "wrong-referee") invalid.state.game_id = "other";
      hook.rerender({ view, live: invalid, clock });
      expect(hook.result.current.turnTimer).toBeNull();
      playback.follow();
      view = { ...view, mode: "live", playing: true };
      hook.rerender({ view, live: invalid, clock });
      expect(hook.result.current.turnTimer).toBeNull();
      expect(clock.frames.size).toBe(0);
      hook.unmount();
    },
  );
});
