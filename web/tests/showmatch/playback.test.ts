import { expect, it } from "vitest";
import { fullTimeline, bidTimeline } from "../timeline/showmatch-test-support";
import { ShowmatchPlayback } from "../../src/showmatch/view/playback";
it("preserves a manually created full opening and both streams at coarse ticks", () => {
  let now = 0;
  const playback = new ShowmatchPlayback(() => now);
  const timeline = fullTimeline();
  playback.accept(timeline, true);
  expect(playback.getSnapshot().time).toBe(0);
  const visited = new Set<string>();
  for (const step of Array.from({ length: 100 }, (_, index) => index)) {
    now = step * 500; playback.tick();
    const state = playback.getSnapshot().state;
    if (state?.kind === "bid")
      state.actions.forEach((action) => visited.add(action.key));
  }
  expect(visited.size).toBe(4);
  expect(playback.getSnapshot().state?.kind).toBe("play");
});
it.each([.5, 1, 2, 4])("uses speed %s and increments same-time seeks", (rate) => {
  let now = 0;
  const playback = new ShowmatchPlayback(() => now);
  playback.accept(fullTimeline(), true); playback.speed(rate);
  now = 100; playback.tick();
  expect(playback.getSnapshot().time).toBe(100 * rate);
  playback.seek(50); const command = playback.getSnapshot().seekCommandId;
  playback.seek(50); expect(playback.getSnapshot().seekCommandId).toBe(command + 1);
});
it("freezes on disconnect and resumes without wall-clock catchup", () => {
  let now = 0;
  const playback = new ShowmatchPlayback(() => now);
  playback.accept(bidTimeline(), true);
  playback.connected(false); now = 5000; playback.tick();
  expect(playback.getSnapshot().time).toBe(0);
  playback.connected(true); now = 5100; playback.tick();
  expect(playback.getSnapshot().time).toBe(100);
});
it("does not replay the opening on a history attachment or a metadata refresh", () => {
  const playback = new ShowmatchPlayback(() => 0);
  const timeline = bidTimeline(); playback.accept(timeline);
  expect(playback.getSnapshot().time).toBeGreaterThan(0);
  playback.accept(structuredClone(timeline), true);
  expect(playback.getSnapshot().time).toBeGreaterThan(0);
});
