/** Explicit new games show one real opening while historical attaches still tail. */
import { describe, expect, it } from "vitest";
import type { Timeline } from "../../src/shared/types";
import { LiveProgress } from "../../src/arena/view/live-progress";
import { initialDeal, nonempty, openingTimeline } from "./new-game.test-support";
import { ArenaPlayback } from "../../src/arena/view/playback";

describe("one real opening after confirmed creation", () => {
  it.each(["base", "finished"])("publishes one zero snapshot for %s prefix", (name) => {
    const timeline = openingTimeline(1800, name);
    const player = new ArenaPlayback(() => 0);
    const times: number[] = [];
    player.subscribe(() => times.push(player.getSnapshot().time));
    player.accept(timeline, { fromStart: true });
    expect(times).toEqual([0]);
    expect(player.getSnapshot()).toMatchObject({
      mode: "live",
      playing: true,
      presentationRate: 1,
      seekCommandId: 0,
    });
    expect(player.getSnapshot().state?.overlay.status).toBe("DEALT");
  });
  it.each([0.5, 1, 2, 4])(
    "uses user %sx during the opening despite a long tail",
    (rate) => {
      let now = 0;
      const player = new ArenaPlayback(() => now);
      player.speed(rate);
      player.accept(openingTimeline(), { fromStart: true });
      expect(player.getSnapshot().presentationRate).toBe(rate);
      now = 100;
      player.tick();
      expect(player.getSnapshot().time).toBe(100 * rate);
      expect(player.getSnapshot().presentationRate).toBe(rate);
    },
  );
  it("does not jump on polls or discard elapsed between frames", () => {
    let now = 0;
    const player = new ArenaPlayback(() => now);
    player.accept(openingTimeline(), { fromStart: true });
    now = 90;
    player.tick();
    now = 100;
    player.accept(openingTimeline(), { fromStart: true });
    expect(player.getSnapshot().time).toBe(90);
    now = 110;
    player.tick();
    expect(player.getSnapshot().time).toBe(110);
    const expanded = openingTimeline();
    expanded.duration_ms += 1000;
    const overlays = expanded.clips.filter((clip) => clip.track === "overlay");
    overlays.at(-1)!.duration_ms += 1000;
    player.accept(expanded);
    expect(player.getSnapshot().time).toBe(110);
    expect(player.getSnapshot().seekCommandId).toBe(0);
  });
  it("evaluates 0/middle/1799/1800 against the actual 54-card deal", () => {
    let now = 0;
    const player = new ArenaPlayback(() => now);
    player.accept(openingTimeline(), { fromStart: true });
    const deal = initialDeal();
    expect(deal.hands.map((hand) => hand.length)).toEqual([20, 17, 17]);
    expect(new Set(deal.hands.flat()).size).toBe(54);
    expect(deal.bottom.every((id) => deal.hands[0].includes(id))).toBe(true);
    for (const time of [0, 900, 1799]) {
      now = time;
      player.tick();
      const state = player.getSnapshot().state!;
      expect(state.overlay.status).toBe("DEALT");
      expect(Object.values(state.overlay.hands).map((hand) => hand.length)).toEqual([
        20, 17, 17,
      ]);
      expect(state.pauses[0]?.progress).toBeCloseTo(time / 1800);
    }
    now = 1800;
    player.tick();
    expect(player.getSnapshot().time).toBe(1800);
    expect(player.getSnapshot().state?.overlay.status).toBe("PLAYING");
    expect(player.getSnapshot().presentationRate).toBeGreaterThan(1);
  });
  it("stops at the real end then presents every pending action and subtitle", () => {
    let now = 0;
    const timeline = openingTimeline();
    const player = new ArenaPlayback(() => now);
    const actions = new Set<number>();
    const subtitles = new Set<number>();
    player.accept(timeline, { fromStart: true });
    now = 10000;
    player.tick();
    expect(player.getSnapshot().time).toBe(1800);
    for (let step = 0; step < 50; step++) {
      now += 10000;
      player.tick();
      const state = player.getSnapshot().state!;
      state.characters.forEach((value) => {
        if (value.active && value.anim === "play_card")
          actions.add(value.clip!.event_seq);
      });
      state.subtitles.forEach((value) => subtitles.add(value.clip.event_seq));
    }
    const expectedActions = timeline.clips.filter(
      (clip) =>
        clip.track.startsWith("anim:") &&
        "anim" in clip.payload &&
        clip.payload.anim === "play_card",
    );
    const expectedText = timeline.clips.filter((clip) => clip.track === "subtitle");
    expect(expectedActions.every((clip) => actions.has(clip.event_seq))).toBe(true);
    expect(expectedText.every((clip) => subtitles.has(clip.event_seq))).toBe(true);
  });
  it("keeps historical first attachment at the tail", () => {
    const player = new ArenaPlayback(() => 0);
    player.accept(openingTimeline());
    expect(player.getSnapshot().time).toBeGreaterThan(1800);
  });
  it("consumes the signal once across clones, revisions and a short null", () => {
    let now = 0;
    const player = new ArenaPlayback(() => now);
    player.accept(openingTimeline(), { fromStart: true });
    now = 400;
    player.tick();
    const revised = openingTimeline();
    revised.rev++;
    player.accept(revised, { fromStart: true });
    expect(player.getSnapshot().time).toBe(400);
    player.accept(null);
    player.accept(revised, { fromStart: true });
    expect(player.getSnapshot().time).toBeGreaterThan(1800);
    expect(player.getSnapshot().seekCommandId).toBe(0);
  });
  it("never applies a late signal to an already attached historical game", () => {
    const player = new ArenaPlayback(() => 0);
    player.accept(openingTimeline());
    const time = player.getSnapshot().time;
    player.accept(openingTimeline(), { fromStart: true });
    expect(player.getSnapshot().time).toBeGreaterThanOrEqual(time);
    expect(player.getSnapshot().state?.overlay.status).not.toBe("DEALT");
    player.accept(null);
    player.accept(openingTimeline(), { fromStart: true });
    expect(player.getSnapshot().time).toBeGreaterThan(1800);
  });
  it.each(["seek", "follow", "toggle"])(
    "%s leaves protection without reopening",
    (command) => {
      const timeline = openingTimeline();
      const player = new ArenaPlayback(() => 0);
      player.accept(timeline, { fromStart: true });
      if (command === "seek") player.seek(900);
      if (command === "follow") player.follow();
      if (command === "toggle") player.toggle();
      player.accept(structuredClone(timeline), { fromStart: true });
      if (command === "toggle") {
        expect(player.getSnapshot()).toMatchObject({ time: 0, playing: false });
        player.toggle();
        player.follow();
        expect(player.getSnapshot().time).toBeGreaterThan(1800);
      } else expect(player.getSnapshot().state?.pauses[0]?.progress ?? 1).not.toBe(0);
      expect(player.getSnapshot().seekCommandId).toBe(1);
    },
  );
  it("does not manufacture an opening when the actual zero window is absent", () => {
    const timeline = openingTimeline(0);
    const player = new ArenaPlayback(() => 0);
    player.accept(timeline, { fromStart: true });
    expect(player.getSnapshot().time).toBe(0);
    expect(player.getSnapshot().state?.overlay.status).toBe("PLAYING");
    expect(player.getSnapshot().presentationRate).toBeGreaterThan(1);
  });
  it("keeps audioSync fixed after the opening; mute restores catchup", () => {
    let now = 0;
    const player = new ArenaPlayback(() => now);
    player.accept(openingTimeline(), { fromStart: true });
    player.audioSync(true);
    now = 1800;
    player.tick();
    expect(player.getSnapshot().presentationRate).toBe(1);
    player.speed(2);
    expect(player.getSnapshot().presentationRate).toBe(2);
    player.audioSync(false);
    expect(player.getSnapshot().presentationRate).toBeGreaterThan(2);
    expect(player.getSnapshot().seekCommandId).toBe(0);
  });
});

describe("opening revisions never reopen or extend protection", () => {
  it("applies shortened and removed windows through public accept and tick", () => {
    let now = 0;
    const player = new ArenaPlayback(() => now);
    player.accept(openingTimeline(), { fromStart: true });
    now = 900;
    player.tick();
    const short = openingTimeline(1000);
    short.rev++;
    player.accept(short, { fromStart: true });
    expect(player.getSnapshot().time).toBe(900);
    now = 1200;
    player.tick();
    expect(player.getSnapshot().time).toBe(1000);
    expect(player.getSnapshot().state?.overlay.status).toBe("PLAYING");
    const removed = openingTimeline(0);
    removed.rev += 2;
    player.accept(removed, { fromStart: true });
    expect(player.getSnapshot().presentationRate).toBeGreaterThan(1);
    const extended = openingTimeline(3000);
    extended.rev += 3;
    player.accept(extended, { fromStart: true });
    expect(player.getSnapshot().presentationRate).toBeGreaterThan(1);
    expect(player.getSnapshot().seekCommandId).toBe(0);
  });
  it("clears the previous game's protection and starts only a new confirmed ID", () => {
    const player = new ArenaPlayback(() => 0);
    player.accept(openingTimeline(), { fromStart: true });
    const historical = openingTimeline();
    historical.game_id = "historical";
    player.accept(historical);
    expect(player.getSnapshot().time).toBeGreaterThan(1800);
    const created = openingTimeline();
    created.game_id = "created";
    player.accept(created, { fromStart: true });
    expect(player.getSnapshot().time).toBe(0);
    expect(player.getSnapshot().state?.overlay.status).toBe("DEALT");
  });
  it("clamps a shortened real interval and does not extend an earlier limit", () => {
    const progress = new LiveProgress();
    const source = openingTimeline();
    progress.reset(source, { fromStart: true });
    expect(progress.opening(source)).toBe(1800);
    const short = openingTimeline(1000);
    short.rev++;
    expect(progress.opening(short)).toBe(1000);
    const longer = openingTimeline(3000);
    longer.rev += 2;
    expect(progress.opening(longer)).toBe(1000);
    expect(progress.advance(longer, 0, 5000)).toBe(1000);
  });
  it("clears a removed interval permanently, preserving pending cues", () => {
    const progress = new LiveProgress();
    const source = openingTimeline();
    progress.reset(source, { fromStart: true });
    const removed: Timeline = openingTimeline(0);
    expect(progress.opening(removed)).toBe(0);
    expect(progress.opening(source)).toBe(0);
    expect(progress.position(source)).toBe(2600);
    progress.reset(source, { fromStart: true });
    progress.clearOpening();
    expect(progress.position(source)).toBe(2600);
  });
  it("ignores a nonzero-start DEALT interval", () => {
    const source = openingTimeline();
    source.clips = nonempty(
      source.clips.map((clip) => {
        if (clip.track === "overlay" && clip.payload.status === "DEALT")
          return { ...clip, start_ms: 1 };
        return clip;
      }),
    );
    const progress = new LiveProgress();
    progress.reset(source, { fromStart: true });
    expect(progress.opening(source)).toBe(0);
  });
});
