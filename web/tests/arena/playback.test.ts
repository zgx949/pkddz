/** Presentation time exercises public show animations and speech. */
import { describe, expect, it } from "vitest";
import { ArenaPlayback } from "../../src/arena/view/playback";
import { timeline } from "./test-support";

describe("live picture and explicit replay", () => {
  it("advances latest thinking, speech and actions within committed bounds", () => {
    let now = 0;
    const playback = new ArenaPlayback(() => now);
    playback.accept(timeline("3"));
    expect(playback.getSnapshot().state?.characters[0].anim).toBe("think");
    now = 300;
    playback.tick();
    expect(playback.getSnapshot().time).toBe(300);
    playback.accept(timeline("5"));
    expect(playback.getSnapshot().time).toBe(800);
    expect(playback.getSnapshot().state?.characters[0].anim).toBe("play_card");
    now = 550;
    playback.tick();
    expect(playback.getSnapshot().state?.subtitles[0]?.clip.payload.text).toBe("三");
    now = 5000;
    playback.tick();
    expect(playback.getSnapshot().time).toBe(1800);
    expect(playback.getSnapshot().timeline?.duration_ms).toBe(1800);
  });
  it("keeps seek in replay until explicitly returning to live", () => {
    const playback = new ArenaPlayback(() => 0);
    playback.accept(timeline("5"));
    playback.seek(250);
    expect(playback.getSnapshot()).toMatchObject({ mode: "replay", playing: false });
    playback.accept(timeline("6"));
    expect(playback.getSnapshot().time).toBe(250);
    playback.follow();
    expect(playback.getSnapshot()).toMatchObject({ mode: "live", time: 1800 });
  });
  it("supports picture pause, rates, cameras and a final endpoint", () => {
    let now = 0;
    const playback = new ArenaPlayback(() => now);
    playback.accept(timeline("5"));
    playback.seek(0);
    playback.speed(2);
    playback.toggle();
    now = 200;
    playback.tick();
    expect(playback.getSnapshot().time).toBe(400);
    playback.camera("top");
    expect(playback.getSnapshot().camera).toBe("top");
    playback.toggle();
    now = 500;
    playback.tick();
    expect(playback.getSnapshot().time).toBe(400);
    playback.seek(1700);
    playback.toggle();
    now = 1000;
    playback.tick();
    expect(playback.getSnapshot()).toMatchObject({
      time: 1800,
      playing: false,
      mode: "replay",
    });
    playback.speed(999);
    expect(playback.getSnapshot().rate).toBe(2);
    playback.seek(Number.NaN);
    expect(playback.getSnapshot().time).toBe(1800);
  });
  it("resets only on an explicitly accepted game change", () => {
    const playback = new ArenaPlayback(() => 0);
    playback.accept(timeline("5"));
    playback.seek(100);
    const next = timeline("3");
    next.game_id = "other";
    playback.accept(next);
    expect(playback.getSnapshot()).toMatchObject({ mode: "live", time: 0 });
    playback.accept(null);
    expect(playback.getSnapshot().state).toBeNull();
  });
});
