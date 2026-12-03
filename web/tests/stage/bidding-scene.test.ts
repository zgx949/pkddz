import { expect, it } from "vitest";
import { evaluateShowmatch } from "../../src/timeline/showmatch-evaluate";
import { actions, bidTimeline } from "../timeline/showmatch-test-support";
import { bidScene, bidRole, BID_WORDS } from "../../src/table/bidding/bidding-presentation";
import { sceneFrame } from "../../src/stage/render/frame";
import { evaluate } from "../../src/timeline/evaluate";
import { sceneTimeline } from "./test-support";
it("keeps old SceneFrame landlord/camera/characters exactly compatible", () => {
  const old = evaluate(sceneTimeline(), 300);
  const frame = sceneFrame(old);
  expect(frame.landlordSeat).toBe(0);
  expect(frame.characters).toBe(old.characters);
  expect(frame.camera).toBe(old.camera);
  expect(sceneFrame(frame)).toBe(frame);
});
it.each(actions())("derives a pose from $payload.action without a clip", (clip) => {
  const state = evaluateShowmatch(bidTimeline(), clip.start_ms + 100);
  if (state.kind !== "bid") throw new Error("Wrong segment");
  const frame = bidScene(state);
  const character = frame.characters[clip.payload.physical_seat];
  expect(character.clip).toBeNull();
  expect(character.mouthOpen).toBe(0);
  expect(frame.landlordSeat).toBeNull();
  expect(BID_WORDS[clip.payload.action]).toBeTruthy();
});
it("never crowns a candidate, and lock chooses the actual physical landlord", () => {
  for (const time of [1200, 2100, 3900]) {
    const state = evaluateShowmatch(bidTimeline(), time);
    if (state.kind === "bid") expect(bidScene(state).landlordSeat).toBeNull();
  }
  const state = evaluateShowmatch(bidTimeline(), 4600);
  if (state.kind !== "bid") throw new Error("Wrong segment");
  expect(bidScene(state).landlordSeat).toBe(state.overlay.landlord_physical_seat);
  expect(bidRole(state, state.overlay.landlord_physical_seat!)).toBe("地主");
});
