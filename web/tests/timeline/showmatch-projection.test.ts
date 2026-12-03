import { expect, it } from "vitest";
import type { ShowmatchMapping } from "../../src/shared/types";
import { evaluate } from "../../src/timeline/evaluate";
import { physicalPlay, physicalPreset, physicalSeats } from "../../src/timeline/showmatch-projection";
import { fullTimeline } from "./showmatch-test-support";
const MAPS: ShowmatchMapping[] = [
  [0, 1, 2], [1, 2, 0], [2, 0, 1], [0, 2, 1], [1, 0, 2], [2, 1, 0],
];
it.each(MAPS)("projects all display seats for %j", (...numbers) => {
  const mapping = numbers as ShowmatchMapping;
  const timeline = fullTimeline();
  const play = timeline.segments[1];
  if (play?.kind !== "play") throw new Error("Missing play");
  const original = JSON.stringify(play.timeline);
  const canonical = evaluate(play.timeline, 1020);
  const state = physicalPlay(canonical, mapping);
  for (const seat of [0, 1, 2] as const) {
    expect(state.characters[mapping[seat]].seat).toBe(mapping[seat]);
    expect(state.overlay.hands[mapping[seat]]).toBe(canonical.overlay.hands[seat]);
    expect(state.overlay.scores[mapping[seat]]).toBe(canonical.overlay.scores[seat]);
    expect(physicalPreset(`closeup_${seat}`, mapping)).toBe(`closeup_${mapping[seat]}`);
  }
  expect(state.overlay.landlord_seat).toBe(mapping[0]);
  expect(state.overlay.last_move?.seat).toBe(mapping[0]);
  expect(state.camera.preset).toBe(physicalPreset(canonical.camera.preset, mapping));
  expect(state.camera.previousPreset)
    .toBe(physicalPreset(canonical.camera.previousPreset, mapping));
  expect(state.audio).toHaveLength(canonical.audio.length);
  expect(state.audio[0]?.seat).toBe(mapping[canonical.audio[0]!.seat]);
  expect(state.audio[0]?.clip.track).toBe(`audio:${mapping[canonical.audio[0]!.seat]}`);
  expect(state.subtitles[0]?.clip.payload.seat)
    .toBe(mapping[canonical.subtitles[0]!.clip.payload.seat]);
  expect(JSON.stringify(play.timeline)).toBe(original);
});
it("binds provider aliases while retaining participant IDs and display names", () => {
  const roster = fullTimeline().roster;
  roster[0].display_name = "自定义长名";
  const seats = physicalSeats(roster);
  expect(seats[0]?.character).toBe("deepseek");
  expect(seats[0]?.agent_id).toBe(roster[0].participant_id);
  expect(seats[0]?.display_name).toBe("自定义长名");
});
