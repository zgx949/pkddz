// @vitest-environment node
/** Focused interval, command priority, envelope and invalid-time probes. */
import { describe, expect, it } from "vitest";
import type { Clip, Timeline } from "../../src/shared/types";
import { evaluate, sampleEnvelope, TimelineEvaluationError } from "../../src/timeline/evaluate";
import { observed, SequentialReference } from "./test-reference";
import { sample, timelineCopy } from "./test-samples";

function timelineWith(extra: Clip[], duration = 1000): Timeline {
  const timeline = timelineCopy("zero_created");
  timeline.duration_ms = duration;
  timeline.clips[0].duration_ms = duration;
  timeline.clips.push(...extra);
  return timeline;
}

function overlapTimeline(): Timeline {
  return timelineWith([
    { id: "think", event_seq: 1, track: "anim:0", start_ms: 0, duration_ms: 500,
      payload: { anim: "think" } },
    { id: "play", event_seq: 2, track: "anim:0", start_ms: 100, duration_ms: 100,
      payload: { anim: "play_card" } },
    { id: "terminal", event_seq: 3, track: "anim:0", start_ms: 300, duration_ms: 100,
      payload: { anim: "win" } },
    { id: "top", event_seq: 1, track: "camera", start_ms: 0, duration_ms: 50,
      payload: { preset: "top", transition_ms: 100 } },
    { id: "close", event_seq: 2, track: "camera", start_ms: 80, duration_ms: 100,
      payload: { preset: "closeup_1", transition_ms: 40 } },
    { id: "a", event_seq: 1, track: "audio:0", start_ms: 20, duration_ms: 100,
      payload: { src: "voice-a", envelope: "env-a" } },
    { id: "b", event_seq: 2, track: "audio:0", start_ms: 40, duration_ms: 60,
      payload: { src: "voice-b", envelope: "env-b" } },
    { id: "sub-a", event_seq: 1, track: "subtitle", start_ms: 20, duration_ms: 50,
      payload: { seat: 0, text: "A" } },
    { id: "sub-b", event_seq: 2, track: "subtitle", start_ms: 40, duration_ms: 60,
      payload: { seat: 1, text: "B" } },
    { id: "fx-a", event_seq: 1, track: "fx", start_ms: 20, duration_ms: 80,
      payload: { fx: "bomb" } },
    { id: "fx-b", event_seq: 2, track: "fx", start_ms: 100, duration_ms: 20,
      payload: { fx: "alert_one" } },
    { id: "sfx", event_seq: 2, track: "sfx", start_ms: 40, duration_ms: 60,
      payload: { arbitrary: { nested: [null, true, 1, "reserved"] } } },
    { id: "pause", event_seq: 2, track: "pause", start_ms: 40, duration_ms: 60,
      payload: {} },
    { id: "zero-audio", event_seq: 4, track: "audio:2", start_ms: 50, duration_ms: 0,
      payload: { src: "zero", envelope: "empty" } },
    { id: "zero-fx", event_seq: 4, track: "fx", start_ms: 50, duration_ms: 0,
      payload: { fx: "rocket" } },
  ]);
}

describe("explicit internal track policies", () => {
  it("supersedes animations, idles transient actions, holds terminal poses", () => {
    const timeline = overlapTimeline();
    expect(evaluate(timeline, 50).characters[0])
      .toMatchObject({ anim: "think", progress: 0.1 });
    expect(evaluate(timeline, 100).characters[0])
      .toMatchObject({ anim: "play_card", progress: 0 });
    expect(evaluate(timeline, 150).characters[0])
      .toMatchObject({ anim: "play_card", progress: 0.5 });
    expect(evaluate(timeline, 200).characters[0]).toMatchObject({
      anim: "idle", progress: 0, clip: null, held: false,
    });
    expect(evaluate(timeline, 400).characters[0]).toMatchObject({
      anim: "win", progress: 1, elapsedMs: 100, active: false, held: true,
    });
    expect(evaluate(timeline, 1000).characters[0].progress).toBe(1);
    expect(evaluate(timeline, 150).characters[1])
      .toMatchObject({ anim: "idle", progress: 0 });
  });

  it("holds cameras in gaps and transitions from previous command targets", () => {
    const timeline = overlapTimeline();
    expect(evaluate(timeline, 0).camera).toMatchObject({
      previousPreset: "wide", preset: "top", transitionProgress: 0,
    });
    expect(evaluate(timeline, 60).camera).toMatchObject({
      preset: "top", transitionProgress: 0.6, active: false,
    });
    expect(evaluate(timeline, 80).camera).toMatchObject({
      previousPreset: "top", preset: "closeup_1", transitionProgress: 0,
    });
    expect(evaluate(timeline, 100).camera.transitionProgress).toBe(0.5);
    expect(evaluate(timeline, 1000).camera).toMatchObject({
      preset: "closeup_1", transitionProgress: 1, active: false,
    });
    expect(evaluate(sample("zero_created").timeline, 0).camera).toMatchObject({
      preset: "wide", previousPreset: "wide", transitionProgress: 1, clip: null,
    });
  });

  it("returns overlapping tracks, half-open adjacency, no zero-length pulses", () => {
    const timeline = overlapTimeline();
    const at50 = evaluate(timeline, 50);
    expect(at50.audio.map((item) => [item.clip.id, item.offsetMs]))
      .toEqual([["a", 30], ["b", 10]]);
    expect(at50.subtitles.map((item) => item.clip.payload.text)).toEqual(["A", "B"]);
    expect(at50.effects.map((item) => item.clip.payload.fx)).toEqual(["bomb"]);
    expect(at50.soundEffects[0]?.clip.payload).toEqual({
      arbitrary: { nested: [null, true, 1, "reserved"] },
    });
    expect(at50.pauses).toHaveLength(1);
    expect(evaluate(timeline, 100).audio.map((item) => item.clip.id)).toEqual(["a"]);
    expect(evaluate(timeline, 100).effects.map((item) => item.clip.payload.fx))
      .toEqual(["alert_one"]);
    expect(evaluate(timeline, 100).subtitles).toEqual([]);
    expect(evaluate(timeline, 100).soundEffects).toEqual([]);
    expect(evaluate(timeline, 100).pauses).toEqual([]);
    expect(evaluate(timeline, 120).audio).toEqual([]);
    expect(evaluate(timeline, 1000).effects).toEqual([]);
  });

  it("orders simultaneous commands by event_seq then ID without mutation", () => {
    const timeline = timelineWith([
      { id: "z", event_seq: 1, track: "anim:1", start_ms: 0, duration_ms: 100,
        payload: { anim: "shocked" } },
      { id: "a", event_seq: 2, track: "anim:1", start_ms: 0, duration_ms: 100,
        payload: { anim: "smug" } },
      { id: "b", event_seq: 2, track: "anim:1", start_ms: 0, duration_ms: 100,
        payload: { anim: "play_card" } },
    ]);
    const before = JSON.stringify(timeline);
    const reordered = { ...timeline, clips: [...timeline.clips].reverse() } as Timeline;
    expect(evaluate(timeline, 50).characters[1])
      .toMatchObject({ anim: "play_card", progress: 0.5 });
    expect(evaluate(reordered, 50)).toEqual(evaluate(timeline, 50));
    expect(JSON.stringify(timeline)).toBe(before);
  });

  it("agrees with the sequential player on overlaps/gaps at every millisecond", () => {
    const timeline = overlapTimeline();
    const player = new SequentialReference(timeline.clips);
    for (let time = 0; time <= timeline.duration_ms; time += 1) {
      expect(observed(evaluate(timeline, time))).toEqual(player.at(time));
    }
  });
});

describe("explicit loaded 20ms envelope samples", () => {
  it("samples exact bins, defaults to silence and never loads a URL", () => {
    const samples = [0.1, 0.5, 0.9];
    expect([0, 19.999, 20, 39.999, 40, 60].map((time) => sampleEnvelope(samples, time)))
      .toEqual([0.1, 0.1, 0.5, 0.5, 0.9, 0]);
    expect(sampleEnvelope([], 0)).toBe(0);
    expect(sampleEnvelope(undefined, 10)).toBe(0);
    const timeline = sample("base").timeline;
    const audio = evaluate(timeline, 1000).audio[0]!;
    const envelopes = { [audio.clip.payload.envelope]: samples };
    expect(evaluate(timeline, 1020, envelopes).characters[0].mouthOpen).toBe(0.5);
    expect(evaluate(timeline, 1040, envelopes).audio[0]?.mouthOpen).toBe(0.9);
    expect(evaluate(timeline, 1041, envelopes).characters[0].mouthOpen).toBe(0);
    expect(evaluate(timeline, 1020).characters[0].mouthOpen).toBe(0);
    envelopes[audio.clip.payload.envelope]![1] = 0.3;
    expect(evaluate(timeline, 1020, envelopes).characters[0].mouthOpen).toBe(0.3);
  });

  it("combines same-seat weights using max and ignores inherited keys", () => {
    const timeline = overlapTimeline();
    const state = evaluate(timeline, 50, { "env-a": [0.1, 0.4], "env-b": [0.8] });
    expect(state.audio.map((audio) => audio.mouthOpen)).toEqual([0.4, 0.8]);
    expect(state.characters[0].mouthOpen).toBe(0.8);
    expect(state.characters[1].mouthOpen).toBe(0);
    const inherited: Record<string, number[]> = Object.create({
      "env-a": [1, 1], "env-b": [1],
    });
    expect(evaluate(timeline, 50, inherited).characters[0].mouthOpen).toBe(0);
  });

  it.each([NaN, Infinity, -Infinity, -0.1, 1.1])(
    "rejects invalid weight %s", (weight) => {
      expect(() => sampleEnvelope([weight], 0)).toThrow(TimelineEvaluationError);
    },
  );

  it.each([NaN, Infinity, -Infinity, -1])("rejects invalid offset %s", (offset) => {
    expect(() => sampleEnvelope([0], offset)).toThrow(TimelineEvaluationError);
  });
});

describe("input temporal policy", () => {
  it("clamps finite overshoot, accepts fractions, preserves endpoint selection", () => {
    const timeline = sample("suspended").timeline;
    expect(evaluate(timeline, -1)).toEqual(evaluate(timeline, 0));
    expect(evaluate(timeline, Number.MAX_VALUE))
      .toEqual(evaluate(timeline, timeline.duration_ms));
    expect(evaluate(timeline, 0.5).characters[0].progress).toBe(0.5 / 800);
  });

  it.each([NaN, Infinity, -Infinity])("rejects nonfinite seek %s", (time) => {
    expect(() => evaluate(sample("base").timeline, time))
      .toThrow(TimelineEvaluationError);
  });

  it.each([NaN, Infinity, -Infinity, -1, 0.5, Number.MAX_SAFE_INTEGER + 1])(
    "rejects invalid wire timestamp %s on every temporal field", (value) => {
      const mutations: ((timeline: Timeline) => void)[] = [
        (timeline) => { timeline.duration_ms = value; },
        (timeline) => { timeline.clips[0].start_ms = value; },
        (timeline) => { timeline.clips[0].duration_ms = value; },
        (timeline) => { timeline.clips[0].event_seq = value; },
        (timeline) => {
          timeline.markers = [{ t_ms: value, label: "x", kind: "highlight" }];
        },
        (timeline) => {
          const clip = timeline.clips.find((item) => item.track === "camera")!;
          clip.payload.transition_ms = value;
        },
      ];
      mutations.forEach((mutate) => {
        const timeline = timelineCopy();
        mutate(timeline);
        expect(() => evaluate(timeline, 0)).toThrow(TimelineEvaluationError);
      });
    },
  );

  it("rejects out-of-axis clips/markers and duplicate clip IDs", () => {
    const timeline = timelineCopy();
    timeline.clips[0].duration_ms = timeline.duration_ms + 1;
    expect(() => evaluate(timeline, 0)).toThrow("exceeds");
    const duplicate = timelineCopy();
    duplicate.clips.push(duplicate.clips[0]);
    expect(() => evaluate(duplicate, 0)).toThrow("Duplicate");
    const marker = timelineCopy();
    marker.markers.push({
      t_ms: marker.duration_ms + 1, label: "x", kind: "highlight",
    });
    expect(() => evaluate(marker, 0)).toThrow("Marker exceeds");
  });

  it("rejects missing/gapped/overlapping/multiple-zero overlays", () => {
    const mutations: ((timeline: Timeline) => void)[] = [
      (timeline) => {
        const clips = timeline.clips.filter((clip) => clip.track !== "overlay");
        timeline.clips = clips as [Clip, ...Clip[]];
      },
      (timeline) => {
        timeline.clips.find((clip) => clip.track === "overlay")!.duration_ms -= 1;
      },
      (timeline) => {
        timeline.clips.find((clip) => clip.track === "overlay")!.duration_ms += 1;
      },
      (timeline) => { timeline.duration_ms += 1; },
    ];
    mutations.forEach((mutate) => {
      const timeline = timelineCopy();
      mutate(timeline);
      expect(() => evaluate(timeline, 0)).toThrow(TimelineEvaluationError);
    });
    const zero = timelineCopy("zero_created");
    zero.clips.push({ ...zero.clips[0], id: "another" });
    expect(() => evaluate(zero, 0)).toThrow(TimelineEvaluationError);
  });

  it("rejects nonfinite nested payload numbers including reserved sfx JSON", () => {
    const timeline = timelineWith([
      { id: "sfx", event_seq: 0, start_ms: 0, duration_ms: 1, track: "sfx",
        payload: { nested: [1, { invalid: Infinity }] } },
    ]);
    expect(() => evaluate(timeline, 0)).toThrow("finite");
  });
});
