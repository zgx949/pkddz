import { describe, expect, it } from "vitest";
import { happyShowmatch, happyTimeline, liftAt, LIFT_MS, LIFT_SUFFIX, sourceTime } from "../../../src/table/happy/timing";
import { timeline } from "../../arena/test-support";
import { fullTimeline } from "../../timeline/showmatch-test-support";
import { evaluate } from "../../../src/timeline/evaluate";
import { evaluateShowmatch } from "../../../src/timeline/showmatch-evaluate";
import { ArenaPlayback } from "../../../src/arena/view/playback";
import { ShowmatchPlayback } from "../../../src/showmatch/view/playback";
import { buildHudFacts } from "../../../src/arena/view/hud-facts";
import { hudFixture, hudView } from "../../arena/hud-facts.test-support";
import { cardFaces, selectedCards } from "../../../src/table/cards/card-model";
import { harness, click, settle, voiceClip } from "../../audio/test-support";

describe("silent selection presentation beats", () => {
  it("holds the real pre-action hand, then flies on the original action with continuous coverage", () => {
    const source = timeline("6"); const before = structuredClone(source);
    const prepared = happyTimeline(source)!;
    const beats = prepared.clips.filter((clip) => clip.id.endsWith(LIFT_SUFFIX));
    expect(beats.length).toBeGreaterThan(0);
    for (const beat of beats) {
      const selection = liftAt(prepared, beat.start_ms + 225)!;
      expect(selection).toBeTruthy();
      const held = evaluate(prepared, beat.start_ms + 449);
      const played = evaluate(prepared, beat.start_ms + 450);
      const key = String(selection.seat) as "0" | "1" | "2";
      expect(held.overlay.hands[key].length - played.overlay.hands[key].length).toBe(selection.text.length);
      expect(played.overlay.last_move?.move.text).toBe(selection.text);
      expect(liftAt(prepared, beat.start_ms + 450)).toBeNull();
      expect(sourceTime(prepared, beat.start_ms + 225)).toBeLessThan(sourceTime(prepared, beat.start_ms + 450));
    }
    expect(evaluate(prepared, prepared.duration_ms).overlay).toEqual(evaluate(source, source.duration_ms).overlay);
    expect(source).toEqual(before);
  });
  it("does not create a selection beat for a PASS or a held last_move snapshot", () => {
    const source = timeline("6");
    const actions = source.clips.filter((clip) => clip.track.startsWith("anim:")
      && "anim" in clip.payload && clip.payload.anim === "play_card");
    const prepared = happyTimeline(source)!;
    expect(prepared.clips.filter((clip) => clip.id.endsWith(LIFT_SUFFIX)).map((clip) => clip.event_seq))
      .toEqual(actions.map((clip) => clip.event_seq));
    expect(happyTimeline(timeline("3"))!.clips.some((clip) => clip.id.endsWith(LIFT_SUFFIX))).toBe(false);
    expect(selectedCards(cardFaces("333"), "PASS")).toEqual([]);
  });
  it("selects exact IDs within a repeated rank and deterministically counts rank-only cards", () => {
    const faces = cardFaces("3334", [2, 1, 0, 4]);
    expect(selectedCards(faces, "33", [1, 2]).map((index) => faces[index]!.id)).toEqual([1, 2]);
    expect(selectedCards(cardFaces("333444"), "334")).toEqual([0, 3, 4]);
    expect(cardFaces("333444").every((face) => !face.suit && face.id === undefined)).toBe(true);
  });
  it("reconstructs exact selected IDs from the next source event without changing live facts", () => {
    const { fixture, live } = hudFixture();
    const prepared = happyTimeline(fixture.timeline)!;
    const beat = prepared.clips.find((clip) => clip.id.endsWith(LIFT_SUFFIX))!;
    const selection = liftAt(prepared, beat.start_ms)!;
    const before = buildHudFacts(hudView(prepared, beat.start_ms), live);
    const after = buildHudFacts(hudView(prepared, selection.at), live);
    const key = String(selection.seat) as "0" | "1" | "2";
    const faces = cardFaces(evaluate(prepared, beat.start_ms).overlay.hands[key], before.cardIdsBySeat?.[key]);
    const indices = selectedCards(faces, selection.text, after.lastMoveCardIds);
    expect(indices.map((index) => faces[index]!.id)).toEqual(after.lastMoveCardIds);
  });
  it.each([0.5, 1, 2, 4])("scales the beat at %sx and cancels cleanly on seek/pause/follow", (rate) => {
    let now = 0; const prepared = happyTimeline(timeline("5"))!;
    const beat = prepared.clips.find((clip) => clip.id.endsWith(LIFT_SUFFIX))!;
    const player = new ArenaPlayback(() => now); player.accept(prepared);
    player.seek(beat.start_ms); player.speed(rate); player.toggle();
    now += 225 / rate; player.tick();
    expect(player.getSnapshot().time).toBe(beat.start_ms + 225);
    player.toggle(); now += 10000; player.tick();
    expect(liftAt(prepared, player.getSnapshot().time)).toBeTruthy();
    player.seek(beat.start_ms + LIFT_MS);
    expect(liftAt(prepared, player.getSnapshot().time)).toBeNull();
    player.follow(); expect(player.getSnapshot().playing).toBe(true);
  });
  it("reserves a full user-rate beat while muted live catchup is active", () => {
    let now = 0; const player = new ArenaPlayback(() => now);
    const prepared = happyTimeline(timeline("5"))!;
    player.accept(prepared);
    const beat = prepared.clips.find((clip) => clip.id.endsWith(LIFT_SUFFIX))!;
    expect(player.getSnapshot().time).toBe(beat.start_ms);
    expect(player.getSnapshot().presentationRate).toBe(1);
    player.accept(structuredClone(prepared)); now = 449; player.tick();
    expect(liftAt(prepared, player.getSnapshot().time)).toBeTruthy();
    now = 450; player.tick(); expect(liftAt(prepared, player.getSnapshot().time)).toBeNull();
  });
  it("preserves showmatch bidding and maps the selected engine seat to physical identity", () => {
    const source = fullTimeline(); const prepared = happyShowmatch(source)!;
    expect(prepared.segments[0]).toBe(source.segments[0]);
    const play = prepared.segments[1]; if (play?.kind !== "play") throw new Error("Missing play");
    const beat = play.timeline.clips.find((clip) => clip.id.endsWith(LIFT_SUFFIX))!;
    const lift = liftAt(play.timeline, beat.start_ms)!;
    const state = evaluateShowmatch(prepared, play.start_ms + lift.at);
    if (state.kind !== "play") throw new Error("Missing play state");
    expect(state.state.overlay.last_move?.seat).toBe(play.engine_to_physical[lift.seat]);
    const player = new ShowmatchPlayback(() => 0); player.accept(prepared, true);
    player.seek(play.start_ms + beat.start_ms + 100);
    expect(player.getSnapshot().state?.kind).toBe("play");
    expect(evaluateShowmatch(prepared, prepared.duration_ms).kind).toBe("play");
  });
  it.each(["classic", "happy"] as const)("skips a hidden opponent beat in %s without seeking or restarting", (mode) => {
    const prepared = happyTimeline(timeline("5"))!;
    const beat = prepared.clips.find((clip) => clip.id.endsWith(LIFT_SUFFIX))!;
    const classic = new ArenaPlayback(() => 0);
    const modern = new ShowmatchPlayback(() => 0);
    let start = beat.start_ms; let end = start + LIFT_MS;
    if (mode === "classic") classic.accept(prepared);
    else {
      const show = happyShowmatch(fullTimeline())!;
      const play = show.segments[1]; if (play?.kind !== "play") throw new Error("Missing play");
      const gap = play.timeline.clips.find((clip) => clip.id.endsWith(LIFT_SUFFIX))!;
      start = play.start_ms + gap.start_ms; end = start + LIFT_MS;
      modern.accept(show, true);
    }
    const player = mode === "classic" ? classic : modern;
    player.seek(start + 100);
    const seekId = player.getSnapshot().seekCommandId;
    player.finishSelection(); expect(player.getSnapshot().time).toBe(start + 100);
    player.toggle(); player.finishSelection();
    expect(player.getSnapshot()).toMatchObject({ time: end, playing: true,
      mode: "replay", seekCommandId: seekId });
    player.finishSelection(); expect(player.getSnapshot().time).toBe(end);
  });
  it("starts a historical showmatch attachment at the latest action's selection beat", () => {
    const source = fullTimeline(); const play = source.segments[1];
    if (play?.kind !== "play") throw new Error("Missing play");
    play.timeline = timeline("5"); play.timeline.game_id = source.game_id;
    play.duration_ms = play.timeline.duration_ms;
    source.duration_ms = play.start_ms + play.duration_ms;
    const prepared = happyShowmatch(source)!;
    const segment = prepared.segments[1]; if (segment?.kind !== "play") throw new Error("Missing play");
    const beat = segment.timeline.clips.find((clip) => clip.id.endsWith(LIFT_SUFFIX))!;
    const player = new ShowmatchPlayback(() => 0); player.accept(prepared);
    expect(player.getSnapshot().time).toBe(segment.start_ms + beat.start_ms);
  });
  it("shifts a voice once, stays silent during lift, and never repeats it on redraws", async () => {
    const source = timeline("5");
    const action = source.clips.find((clip) => clip.track === "overlay" && clip.payload.last_move)!;
    source.duration_ms += 3000;
    const final = source.clips.filter((clip) => clip.track === "overlay").at(-1)!;
    final.duration_ms += 3000;
    source.clips.push(voiceClip({ start_ms: action.start_ms, event_seq: action.event_seq }));
    const prepared = happyTimeline(source)!;
    const lift = prepared.clips.find((clip) => clip.id.endsWith(LIFT_SUFFIX))!;
    const h = harness();
    const frame = (time: number) => ({ state: evaluate(prepared, time), playing: true,
      rate: 1, seekId: 0, identity: { gameId: prepared.game_id, revision: prepared.rev } });
    h.audio.update(frame(lift.start_ms)); await h.audio.enable(click); await settle();
    expect(h.runtime.voice).not.toHaveBeenCalled();
    h.advance(450); h.audio.update(frame(lift.start_ms + 450)); await settle();
    h.audio.update(frame(lift.start_ms + 450)); await settle();
    expect(h.runtime.voice).toHaveBeenCalledOnce();
    expect(prepared.clips.filter((clip) => clip.id === "voice")).toHaveLength(1);
    h.audio.dispose();
  });
});
