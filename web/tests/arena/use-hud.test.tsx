/** Injected clock proves countdown gating, re-anchoring and cancellation. */
import { StrictMode } from "react";
import { act, renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { TestClock } from "../table/overlay/test-support";
import { hudFixture, hudView } from "./hud-facts.test-support";
import { useHud } from "../../src/arena/view/use-hud";

function setup() {
  const { fixture, live } = hudFixture();
  const clock = new TestClock();
  const view = hudView(fixture.timeline, 0);
  return { live, clock, view, connected: true };
}
describe("optional live HUD clock", () => {
  it("anchors to monotonic budget, clamps to zero and cleans up on unmount", () => {
    const input = setup();
    const { result, unmount } = renderHook(
      (props) =>
        useHud(props.view, props.live, {
          clock: props.clock,
          connected: props.connected,
        }),
      { initialProps: input },
    );
    expect(result.current.turnTimer?.remainingMs).toBe(12000);
    act(() => input.clock.advance(1250));
    expect(result.current.turnTimer?.remainingMs).toBe(10750);
    act(() => input.clock.advance(20000));
    expect(result.current.turnTimer?.remainingMs).toBe(0);
    expect(input.clock.frames.size).toBe(0);
    unmount();
    expect(input.clock.frames.size).toBe(0);
  });
  it.each(["paused", "stopped", "error", "disconnected", "playback-pause"])(
    "%s freezes without charging elapsed time and resumes from frozen remainder",
    (mode) => {
      const input = setup();
      const { result, rerender, unmount } = renderHook(
        (props) =>
          useHud(props.view, props.live, {
            clock: props.clock,
            connected: props.connected,
          }),
        { initialProps: input },
      );
      act(() => input.clock.advance(2000));
      const paused = structuredClone({ live: input.live, view: input.view });
      if (mode === "disconnected") input.connected = false;
      else if (mode === "playback-pause") paused.view.playing = false;
      else paused.live.status = mode as "paused" | "stopped" | "error";
      rerender({ ...input, ...paused });
      expect(result.current.turnTimer?.frozen).toBe(true);
      const held = result.current.turnTimer?.remainingMs;
      expect(input.clock.frames.size).toBe(0);
      act(() => input.clock.advance(30000));
      expect(result.current.turnTimer?.remainingMs).toBe(held);
      input.connected = true;
      rerender({ ...input });
      expect(result.current.turnTimer?.remainingMs).toBe(held);
      act(() => input.clock.advance(1000));
      expect(result.current.turnTimer?.remainingMs).toBe(Number(held) - 1000);
      unmount();
      expect(input.clock.frames.size).toBe(0);
    },
  );
  it("hides for replay, absent budget/thinking seat and mismatched games", () => {
    const input = setup();
    const { result, rerender, unmount } = renderHook(
      (props) => useHud(props.view, props.live, { clock: props.clock }),
      { initialProps: input },
    );
    rerender({ ...input, view: { ...input.view, mode: "replay" } });
    expect(result.current.turnTimer).toBeNull();
    expect(input.clock.frames.size).toBe(0);
    rerender({ ...input, live: { ...input.live, thinking_seat: null } });
    expect(result.current.turnTimer).toBeNull();
    rerender({
      ...input,
      live: { ...input.live, state: { ...input.live.state, budget: null } },
    });
    expect(result.current.turnTimer).toBeNull();
    rerender({ ...input, live: { ...input.live, game_id: "other" } });
    expect(result.current.turnTimer).toBeNull();
    unmount();
  });
  it("does not reanchor identical polls and resets new seq/budget and turn", () => {
    const input = setup();
    const { result, rerender, unmount } = renderHook(
      (props) => useHud(props.view, props.live, { clock: props.clock }),
      { initialProps: input },
    );
    act(() => input.clock.advance(3000));
    rerender({ ...input, live: structuredClone(input.live) });
    expect(result.current.turnTimer?.remainingMs).toBe(9000);
    const fresh = structuredClone(input.live);
    fresh.seq += 1;
    fresh.state.budget!.time_left_ms = 8000;
    rerender({ ...input, live: fresh });
    expect(result.current.turnTimer?.remainingMs).toBe(8000);
    expect(result.current.turnTimer?.maxMs).toBe(12000);
    fresh.state.turn_id = 4;
    fresh.state.budget!.time_left_ms = 120000;
    rerender({ ...input, live: { ...fresh },
      view: hudView(input.view.timeline!, 10798) });
    expect(result.current.turnTimer?.remainingMs).toBe(120000);
    unmount();
    expect(input.clock.frames.size).toBe(0);
  });
  it("clamps backward clock samples and cancels StrictMode remount frames", () => {
    const input = setup();
    const { result, unmount } = renderHook(() =>
      useHud(input.view, input.live, { clock: input.clock }),
    { wrapper: StrictMode });
    expect(input.clock.frames.size).toBe(1);
    act(() => input.clock.advance(3000));
    expect(result.current.turnTimer?.remainingMs).toBe(9000);
    act(() => input.clock.advance(-1000));
    expect(result.current.turnTimer?.remainingMs).toBe(9000);
    unmount();
    expect(input.clock.frames.size).toBe(0);
  });

});
