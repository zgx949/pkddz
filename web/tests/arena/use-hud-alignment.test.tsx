/** Live facts may lead visual cues; only the displayed turn can carry a timer. */
import { act, render, renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { StageOverlay } from "../../src/table/overlay/StageOverlay";
import { TestClock } from "../table/overlay/test-support";
import { hudFixture, hudView } from "./hud-facts.test-support";
import { useHud } from "../../src/arena/view/use-hud";

function fixture(time = 0) {
  const { fixture: source, live } = hudFixture();
  live.state.turn_id = 4;
  const view = hudView(source.timeline, time);
  return { live, view, clock: new TestClock() };
}
describe("timer and evaluated overlay alignment", () => {
  it("hides the same-seat old turn until real turn four is displayed", () => {
    const input = fixture();
    input.live.state.budget!.time_left_ms = 120000;
    const hook = renderHook((p) => useHud(p.view, p.live, { clock: p.clock }),
      { initialProps: input });
    expect(input.view.state?.overlay.turn_id).toBe(1);
    expect(input.view.state?.overlay.seat).toBe(0);
    expect(hook.result.current.turnTimer).toBeNull();
    const display = render(<StageOverlay state={input.view.state!}
      seats={input.view.timeline!.seats} durationMs={13598} playing={false}
      hud={hook.result.current} />);
    expect(display.container.querySelector(".hud-clock strong")?.textContent)
      .toBe("--");
    const current = hudView(input.view.timeline!, 10798);
    expect(current.state?.overlay.turn_id).toBe(input.live.state.turn_id);
    expect(current.state?.overlay.seat).toBe(input.live.thinking_seat);
    expect(current.state?.overlay.status).toBe("PLAYING");
    hook.rerender({ ...input, view: current });
    expect(hook.result.current.turnTimer?.remainingMs).toBe(120000);
    display.rerender(<StageOverlay state={current.state!}
      seats={current.timeline!.seats} durationMs={13598} playing={false}
      hud={hook.result.current} />);
    expect(display.container.querySelector(".hud-clock strong")?.textContent)
      .toBe("120");
    hook.unmount();
    expect(input.clock.frames.size).toBe(0);
  });
  it("rechecks every visual change and keeps the current live budget anchor", () => {
    const input = fixture(10798);
    const seen: Array<{ turn: number | null; timer: number | null }> = [];
    const hook = renderHook((p) => {
      const hud = useHud(p.view, p.live, { clock: p.clock });
      seen.push({ turn: p.view.state!.overlay.turn_id,
        timer: hud.turnTimer?.remainingMs ?? null });
      return hud;
    }, { initialProps: input });
    act(() => input.clock.advance(2000));
    hook.rerender({ ...input, view: hudView(input.view.timeline!, 0) });
    expect(hook.result.current.turnTimer).toBeNull();
    act(() => input.clock.advance(1000));
    hook.rerender({ ...input, view: hudView(input.view.timeline!, 10798) });
    expect(hook.result.current.turnTimer?.remainingMs).toBe(9000);
    expect(seen.filter((value) => value.turn === 1).every((value) =>
      value.timer === null)).toBe(true);
    hook.unmount();
  });
  it("accepts newer read-only seq and budget in the same displayed turn", () => {
    const input = fixture(10798);
    const hook = renderHook((p) => useHud(p.view, p.live, { clock: p.clock }),
      { initialProps: input });
    const live = structuredClone(input.live);
    live.seq += 1;
    live.state.budget!.time_left_ms = 7000;
    hook.rerender({ ...input, live });
    expect(hook.result.current.turnTimer?.remainingMs).toBe(7000);
    expect(hook.result.current.turnTimer?.maxMs).toBe(12000);
    act(() => input.clock.advance(1000));
    expect(hook.result.current.turnTimer?.remainingMs).toBe(6000);
    hook.unmount();
  });
  it.each(["other-seat", "null-view", "other-referee", "finished", "dealt"])(
    "%s hides the timer as a defensive display boundary", (boundary) => {
      const input = fixture(10798);
      if (boundary === "other-seat") input.live.thinking_seat = 1;
      if (boundary === "null-view") input.view.state = null;
      if (boundary === "other-referee") input.live.state.game_id = "other";
      if (boundary === "finished" || boundary === "dealt") {
        const status = "FINISHED" as const;
        if (boundary === "dealt") {
          input.view.state = { ...input.view.state!, overlay: {
            ...input.view.state!.overlay, status: "DEALT" } };
        } else input.view.state = { ...input.view.state!, overlay: {
          ...input.view.state!.overlay, status } };
      }
      const hook = renderHook(() => useHud(input.view, input.live,
        { clock: input.clock }));
      expect(hook.result.current.turnTimer).toBeNull();
      hook.unmount();
      expect(input.clock.frames.size).toBe(0);
    },
  );
});
