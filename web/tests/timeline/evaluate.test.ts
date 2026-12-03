// @vitest-environment node
/** Public backend fixtures + independent forward-only player establish AC-10. */
import Ajv2020 from "ajv/dist/2020.js";
import { describe, expect, it, vi } from "vitest";
import schema from "../../src/shared/contracts.schema.json";
import type { Clip, OverlayClip, Timeline } from "../../src/shared/types";
import { evaluate } from "../../src/timeline/evaluate";
import { observed, SequentialReference } from "./test-reference";
import { sample, samples, seekTimes, timelineCopy } from "./test-samples";

function boundaries(timeline: Timeline): number[] {
  return timeline.clips.flatMap((clip) => [
    clip.start_ms - 0.5, clip.start_ms, clip.start_ms + 0.5,
    clip.start_ms + clip.duration_ms - 0.5,
    clip.start_ms + clip.duration_ms, clip.start_ms + clip.duration_ms + 0.5,
  ]).filter((time) => time >= 0 && time <= timeline.duration_ms);
}

function expectedStates(timeline: Timeline, times: number[]) {
  const player = new SequentialReference(timeline.clips);
  const sortedTimes = [...new Set(times)].sort((left, right) => left - right);
  return new Map(sortedTimes.map((time) => [time, player.at(time)]));
}

function overlayClip(timeline: Timeline, id: string): OverlayClip {
  const clip = timeline.clips.find((item) => item.id === id);
  if (clip === undefined || clip.track !== "overlay") {
    throw new Error("Missing overlay");
  }
  return clip;
}

function clipAt(timeline: Timeline, event: number, track: Clip["track"]): Clip {
  const clip = timeline.clips.find((item) =>
    item.event_seq === event && item.track === track,
  );
  if (clip === undefined) throw new Error(`Missing ${event}/${track}`);
  return clip;
}

describe("real public T25 compile/apply_overrides output", () => {
  it("validates all samples against the generated authoritative schema", () => {
    const validator = new Ajv2020({ strict: false, strictNumbers: true });
    validator.addSchema(schema, "contracts");
    expect(Object.keys(samples)).toHaveLength(16);
    for (const fixture of Object.values(samples)) {
      const valid = validator.validate(
        { $ref: "contracts#/$defs/Timeline" }, fixture.timeline,
      );
      expect(valid, JSON.stringify(validator.errors)).toBe(true);
      fixture.events.forEach((event) => {
        expect(validator.validate({ $ref: "contracts#/$defs/Event" }, event))
          .toBe(true);
      });
    }
  });

  it.each(Object.keys(samples))("%s: 80 seeks, edges, fold and sequential", (name) => {
    const fixture = sample(name);
    const timeline = fixture.timeline;
    const seeks = seekTimes(timeline.duration_ms);
    const times = [0, timeline.duration_ms, ...seeks, ...boundaries(timeline)];
    const reference = expectedStates(timeline, times);
    const before = JSON.stringify(timeline);
    for (const time of [...seeks, ...[...times].reverse(), ...times]) {
      const state = evaluate(timeline, time);
      expect(observed(state), `${name} @ ${time}`).toEqual(reference.get(time));
      const clip = overlayClip(timeline, state.overlayClipId);
      expect(state.overlay, `real fold prefix ${clip.event_seq}`).toEqual(
        fixture.folds[String(clip.event_seq)],
      );
      expect(state.overlay.turn_id === null).toBe(state.overlay.seat === null);
    }
    expect(JSON.stringify(timeline)).toBe(before);
    if (timeline.duration_ms > 0) {
      expect(seeks.filter((time, index) => time > (seeks[index - 1] ?? time)).length)
        .toBeGreaterThan(25);
      expect(seeks.filter((time, index) => time < (seeks[index - 1] ?? time)).length)
        .toBeGreaterThan(25);
    }
  });

  it.each([
    ["set_camera", 13598], ["set_taunt", 16099], ["set_think_ms", 12799],
    ["insert_pause", 13615], ["slowmo", 15931], ["add_marker", 13598],
  ])("%s rebuilds overlays while preserving event facts", (name, duration) => {
    const timeline = sample(String(name)).timeline;
    expect(timeline.rev).toBe(2);
    expect(timeline.duration_ms).toBe(duration);
    expect(sample(String(name)).event_sha256).toBe(sample("base").event_sha256);
    expect(evaluate(timeline, timeline.duration_ms).overlay.scores).toEqual([-2, 1, 1]);
  });

  it("uses real media intervals and applies compiled slowmo once", () => {
    const taunt = sample("set_taunt").timeline;
    expect(clipAt(taunt, 3, "audio:0").duration_ms).toBe(3301);
    expect(evaluate(taunt, 1000).subtitles[0]?.clip.payload.text).toBe("新台词");
    expect(evaluate(taunt, 4300.5).audio[0]?.offsetMs).toBe(3300.5);
    expect(evaluate(taunt, 4301).audio).toEqual([]);
    expect(evaluate(taunt, 4301).subtitles).toEqual([]);
    const slowmo = sample("slowmo").timeline;
    const audio = clipAt(slowmo, 3, "audio:0");
    expect([audio.start_ms, audio.duration_ms]).toEqual([1467, 41]);
    expect(clipAt(slowmo, 3, "anim:0").duration_ms).toBe(2000);
    expect(evaluate(slowmo, 1487).audio[0]?.offsetMs).toBe(20);
    expect(evaluate(slowmo, 1800).characters[0].progress).toBe(0.5);
    expect(evaluate(slowmo, 1508).audio).toEqual([]);
    expect(evaluate(slowmo, 1508).subtitles).toEqual([]);
    expect(evaluate(sample("set_camera").timeline, 950).camera).toMatchObject({
      preset: "top", transitionProgress: 0.5,
    });
    expect(evaluate(sample("insert_pause").timeline, 1800).pauses).toHaveLength(1);
    const thought = evaluate(sample("set_think_ms").timeline, 0.5);
    expect(thought.characters[0].progress).toBe(0.5);
    expect(sample("add_marker").timeline.markers).toEqual([
      { t_ms: 800, label: "highlight", kind: "highlight" },
    ]);
  });

  it("retains official scores and last_move in both terminal outcomes", () => {
    const finished = sample("finished").timeline;
    const final = evaluate(finished, finished.duration_ms);
    expect(final.overlay).toMatchObject({
      status: "FINISHED", hands: { "0": "" }, scores: [2, -1, -1],
      turn_id: null, seat: null,
      last_move: {
        seat: 0, move: { kind: "bomb", main_rank: 4, length: 1, text: "7777" },
      },
    });
    const poses = final.characters.map((character) =>
      [character.anim, character.progress, character.held],
    );
    expect(poses).toEqual([["win", 1, true], ["lose", 1, true], ["lose", 1, true]]);
    expect(final.effects).toEqual([]);
    const forfeited = sample("rocket_forfeit").timeline;
    expect(evaluate(forfeited, forfeited.duration_ms).overlay).toMatchObject({
      status: "FORFEITED", turn_id: null, seat: null, scores: [2, -1, -1],
      last_move: {
        seat: 0, move: { kind: "rocket", main_rank: 14, length: 1, text: "XD" },
      },
    });
    const base = sample("base").timeline;
    expect(evaluate(base, base.duration_ms).overlay).toMatchObject({
      status: "FORFEITED", scores: [-2, 1, 1], last_move: null,
    });
  });

  it("preserves suspended active-turn pairing and zero-duration endpoint facts", () => {
    const suspended = sample("suspended").timeline;
    expect(evaluate(suspended, suspended.duration_ms).overlay).toMatchObject({
      status: "SUSPENDED", turn_id: 2, seat: 1,
      last_move: { seat: 0, move: { text: "3" } }, scores: [0, 0, 0],
    });
    const endpoint = suspended.clips.filter((clip) => clip.track === "overlay").at(-1);
    expect(endpoint?.duration_ms).toBe(0);
    const before = evaluate(suspended, suspended.duration_ms - 0.5);
    expect(before.overlay.status).toBe("PLAYING");
    const visible = sample("visible_resume").timeline;
    const status = (event: number) => {
      const clip = clipAt(visible, event, "overlay");
      return evaluate(visible, clip.start_ms).overlay;
    };
    expect(status(0).status).toBe("CREATED");
    expect(status(1).status).toBe("DEALT");
    expect(status(3)).toMatchObject({ status: "SUSPENDED", turn_id: 1, seat: 0 });
    expect(status(4)).toMatchObject({ status: "PLAYING", turn_id: 1, seat: 0 });
    expect(sample("resumed").timeline.duration_ms)
      .toBe(sample("base").timeline.duration_ms);
  });

  it("evaluates an all-zero timeline from its latest same-time compiled fact", () => {
    expect(evaluate(sample("zero_created").timeline, 0).overlay.status).toBe("CREATED");
    const dealt = sample("zero_dealt").timeline;
    expect(dealt.duration_ms).toBe(0);
    expect(dealt.clips.filter((clip) => clip.track === "overlay")).toHaveLength(1);
    expect(evaluate(dealt, 0).overlay).toMatchObject({
      status: "DEALT", cards_left: { "0": 20, "1": 17, "2": 17 },
    });
    expect(evaluate(dealt, 0).overlayClipId).toBe("e1:overlay");
    expect(evaluate(dealt, 0).camera.preset).toBe("top");
  });

  it("advances explicit time at 0.5..8x and pause with unchanged offsets", () => {
    const timeline = sample("base").timeline;
    for (const rate of [0.5, 1, 2, 4, 8]) {
      const time = 1000 + 2 * rate;
      const state = evaluate(timeline, time);
      expect(state.audio[0]?.offsetMs).toBe(2 * rate);
      expect(evaluate(timeline, time)).toEqual(state);
    }
    const time = 1010;
    const frozen = evaluate(timeline, time);
    expect(evaluate(timeline, time)).toEqual(frozen);
    expect(evaluate(timeline, 1000).audio[0]?.offsetMs).toBe(0);
  });

  it("isolates references and needs no clock/random/network/browser", () => {
    const timeline = timelineCopy();
    const twin = timelineCopy();
    const forbid = () => { throw new Error("Unexpected side effect"); };
    vi.spyOn(Date, "now").mockImplementation(forbid);
    vi.spyOn(Math, "random").mockImplementation(forbid);
    vi.spyOn(performance, "now").mockImplementation(forbid);
    vi.stubGlobal("fetch", forbid);
    try {
      const first = evaluate(timeline, 1020);
      const second = evaluate(timeline, 1020);
      expect(second.overlay).not.toBe(first.overlay);
      expect(second.audio[0]?.clip).not.toBe(first.audio[0]?.clip);
      expect(evaluate(twin, 1020)).toEqual(first);
      expect(evaluate(timeline, 0).audio).toEqual([]);
      expect(evaluate(timeline, 1020)).toEqual(first);
      expect(first.overlay)
        .not.toBe(overlayClip(timeline, first.overlayClipId).payload);
      expect(Object.isFrozen(first.overlay.hands)).toBe(true);
      expect(Object.isFrozen(first.characters[0].clip?.payload)).toBe(true);
      expect(Object.isFrozen(timeline)).toBe(false);
      const overlay = overlayClip(timeline, first.overlayClipId);
      overlay.payload.hands["0"] = "";
      expect(first.overlay.hands["0"])
        .toBe(overlayClip(twin, overlay.id).payload.hands["0"]);
    } finally {
      vi.unstubAllGlobals();
      vi.restoreAllMocks();
    }
  });
});
