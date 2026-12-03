import { expect, it } from "vitest";
import { fullTimeline } from "../timeline/showmatch-test-support";
import { ShowmatchPlayback } from "../../src/showmatch/view/playback";
import { showmatchAudioAllowed, showmatchAudioFrame } from "../../src/showmatch/view/use-showmatch-audio";

it("lets the presentation finish its remaining voices after the backend finishes", () => {
  let now = 0;
  const playback = new ShowmatchPlayback(() => now);
  const timeline = fullTimeline();
  playback.accept(timeline, true);
  now = 5300; playback.tick();
  const view = playback.getSnapshot();
  expect(view.time).toBeLessThan(timeline.duration_ms);
  const allowed = showmatchAudioAllowed(true, "finished", view);
  expect(allowed).toBe(true);
  expect(showmatchAudioFrame(view, allowed).playing).toBe(true);
  expect(showmatchAudioAllowed(false, "finished", view)).toBe(false);
  expect(showmatchAudioAllowed(true, "error", view)).toBe(false);
  playback.seek(view.time);
  expect(showmatchAudioFrame(playback.getSnapshot(), true).playing).toBe(false);
  playback.follow();
  for (let index = 0; index < 100; index++) {
    now += 1000; playback.tick();
  }
  expect(showmatchAudioAllowed(true, "finished", playback.getSnapshot())).toBe(false);
});
