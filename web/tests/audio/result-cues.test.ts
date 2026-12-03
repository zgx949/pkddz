/** P2-3: real GameEngine results compiled by the backend preserve seat zero's view. */
import { describe, expect, it } from "vitest";
import type { Timeline } from "../../src/shared/types";
import { evaluate } from "../../src/timeline/evaluate";
import antiSpring from "./fixtures/anti-spring-timeline.json";
import landlordSpring from "./fixtures/landlord-spring-timeline.json";
import { click, harness } from "./test-support";
import type { AudioFrame } from "../../src/audio/types";

function terminal(timeline: Timeline) {
  const clip = timeline.clips.find((item) =>
    item.track === "overlay" && item.payload.status === "FINISHED")!;
  const frame = (time: number): AudioFrame => ({
    state: evaluate(timeline, time), playing: true, rate: 1, seekId: 0,
    identity: { gameId: timeline.game_id, revision: timeline.rev },
  });
  return { frame, at: clip.start_ms };
}

describe("spring terminal results", () => {
  it.each([
    { timeline: antiSpring, cue: "lose", scores: [-2, 1, 1] },
    { timeline: landlordSpring, cue: "win", scores: [2, -1, -1] },
  ])("keeps $cue for real official scores $scores", async (sample) => {
    const timeline = sample.timeline as unknown as Timeline;
    const end = terminal(timeline);
    const h = harness(); const state = end.frame(end.at).state!;
    expect(state.overlay.scores).toEqual(sample.scores);
    expect(state.characters[0].anim).toBe(sample.cue);
    expect(state.effects.map((item) => item.clip.payload.fx)).toContain("spring");
    h.audio.update(end.frame(end.at - 1)); await h.audio.enable(click);
    h.advance(1); h.audio.update(end.frame(end.at));
    h.audio.update(end.frame(end.at)); h.advance(10);
    h.audio.update(end.frame(end.at + 10));
    expect(h.runtime.cue).toHaveBeenCalledTimes(1);
    expect(h.runtime.cue).toHaveBeenCalledWith(sample.cue, 0.5, 1);
    h.audio.update({ ...end.frame(end.at - 1), seekId: 1 });
    h.advance(1); h.audio.update({ ...end.frame(end.at), seekId: 1 });
    expect(h.handles[0]!.stop).toHaveBeenCalledTimes(1);
    expect(h.runtime.cue).toHaveBeenCalledTimes(2); h.audio.dispose();
  });

  it("uses the official seat zero score if its result pose is absent", async () => {
    const end = terminal(antiSpring as unknown as Timeline);
    const after = end.frame(end.at);
    const state = after.state!;
    const characters = state.characters.map((character) => ({
      ...character, anim: "idle", clip: null,
    })) as unknown as typeof state.characters;
    const h = harness(); h.audio.update(end.frame(end.at - 1));
    await h.audio.enable(click); h.advance(1);
    h.audio.update({ ...after, state: { ...state, characters } });
    expect(h.runtime.cue).toHaveBeenCalledWith("lose", 0.5, 1); h.audio.dispose();
  });

  it("does not invent a win for a standalone spring with no result", async () => {
    const end = terminal(antiSpring as unknown as Timeline);
    const after = end.frame(end.at);
    const state = after.state!;
    const characters = state.characters.map((character) => ({
      ...character, anim: "idle", clip: null,
    })) as unknown as typeof state.characters;
    const h = harness(); h.audio.update(end.frame(end.at - 1));
    await h.audio.enable(click); h.advance(1);
    h.audio.update({ ...after, state: { ...state, characters,
      overlay: { ...state.overlay, status: "PLAYING", scores: [0, 0, 0] } } });
    expect(h.runtime.cue).not.toHaveBeenCalled(); h.audio.dispose();
  });
});
