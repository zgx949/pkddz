/** Only a matching optional home signal enables the opening. */
import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { openingTimeline } from "./new-game.test-support";
import { usePlayback } from "../../src/arena/view/use-playback";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});
it.each(["matching", "wrong", "omitted"])("uses %s created identity", (kind) => {
  vi.spyOn(window, "requestAnimationFrame").mockReturnValue(1);
  vi.spyOn(window, "cancelAnimationFrame").mockImplementation(() => {});
  const timeline = openingTimeline();
  let signal: string | null = null;
  if (kind === "matching") signal = timeline.game_id;
  if (kind === "wrong") signal = "unrelated";
  const h = renderHook(() => usePlayback(timeline, signal));
  if (kind === "matching") expect(h.result.current.view.time).toBe(0);
  else expect(h.result.current.view.time).toBeGreaterThan(1800);
  expect(h.result.current.view.seekCommandId).toBe(0);
  h.unmount();
});
it("does not replay when the same created ID or live clone rerenders", () => {
  vi.spyOn(window, "requestAnimationFrame").mockReturnValue(1);
  vi.spyOn(window, "cancelAnimationFrame").mockImplementation(() => {});
  const timeline = openingTimeline();
  const h = renderHook((props) => usePlayback(props.timeline, props.id), {
    initialProps: { timeline, id: timeline.game_id },
  });
  act(() => h.result.current.playback.seek(900));
  h.rerender({ timeline: structuredClone(timeline), id: timeline.game_id });
  expect(h.result.current.view).toMatchObject({ time: 900, mode: "replay" });
  h.unmount();
});
