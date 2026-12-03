import { expect, it } from "vitest";
import { evaluateShowmatch } from "../../src/timeline/showmatch-evaluate";
import { bidTimeline, fullTimeline, initialTimeline } from "../timeline/showmatch-test-support";
import { BidAudio } from "../../src/audio/bidding/bid-audio";
import { harness, settle, deferred } from "./test-support";
function frame(time: number, seekId = 0) {
  return { state: evaluateShowmatch(bidTimeline(), time), playing: true,
    rate: 1, seekId };
}
it("uses source crossings once, and seek/reverse are quiet", async () => {
  const { runtime } = harness();
  const audio = new BidAudio(() => 0);
  audio.attach(runtime, () => { throw new Error("Unexpected failure"); });
  audio.update(frame(1000), true); await settle();
  audio.update(frame(1150), true); await settle();
  expect(runtime.voice).toHaveBeenCalledOnce();
  audio.update(frame(1150), true); audio.update(frame(1150, 1), true);
  audio.update(frame(1000, 1), true); await settle();
  expect(runtime.voice).toHaveBeenCalledOnce();
  audio.dispose();
});
it("cancels paused voices and discards late loads after the window", async () => {
  const { runtime } = harness();
  const pending = deferred<{ duration: number }>();
  runtime.load = () => pending.promise;
  const audio = new BidAudio(() => 0);
  audio.attach(runtime, () => {});
  audio.update(frame(1000), true); audio.update(frame(1150), true);
  audio.update(frame(1750), true);
  pending.resolve({ duration: .5 }); await settle();
  expect(runtime.voice).not.toHaveBeenCalled();
  audio.dispose(); audio.dispose();
});
it("stops every active handle before disposal", async () => {
  const { runtime, handles } = harness();
  const audio = new BidAudio(() => 0);
  audio.attach(runtime, () => {}); await settle();
  audio.update(frame(1000), true); audio.update(frame(1150), true); await settle();
  audio.update({ ...frame(1200), playing: false }, true);
  expect(handles[0]?.stop).toHaveBeenCalledOnce();
  audio.dispose();
});
it("plays a newly appended action at an observed endpoint once", async () => {
  const { runtime } = harness();
  const audio = new BidAudio(() => 0);
  audio.attach(runtime, () => {}); await settle();
  audio.update({ ...frame(1100),
    state: evaluateShowmatch(initialTimeline(), 1100) }, true);
  audio.update(frame(1100), true); await settle();
  expect(runtime.voice).toHaveBeenCalledOnce();
  audio.update(frame(1100), true); await settle();
  expect(runtime.voice).toHaveBeenCalledOnce();
  audio.dispose();
});

it("lets the last bid voice finish across the normal bid-to-play boundary", async () => {
  const { runtime, handles } = harness();
  const audio = new BidAudio(() => 0);
  audio.attach(runtime, () => {}); await settle();
  const timeline = fullTimeline();
  const update = (time: number) => audio.update({
    state: evaluateShowmatch(timeline, time), playing: true, rate: 1, seekId: 0,
  }, true);
  update(1000); update(1150); await settle();
  const handle = handles[0]!;
  const play = timeline.segments[1]!;
  if (play.kind !== "play") throw new Error("Missing play segment");
  update(play.start_ms);
  expect(handle.stop).not.toHaveBeenCalled();
  audio.dispose(); expect(handle.stop).toHaveBeenCalledOnce();
});
