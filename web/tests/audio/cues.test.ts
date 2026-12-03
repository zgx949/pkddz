/** Cues are short, deterministic and emitted only on continuous forward crossings. */
import { describe, expect, it } from "vitest";
import type { Clip } from "../../src/shared/types";
import { cueNotes } from "../../src/audio/voices/synthesis";
import { click, harness, makeFrame, settle } from "./test-support";
import type { CueName } from "../../src/audio/types";

function fx(name: "bomb" | "rocket" | "plane" | "alert_one", seq = 2): Clip {
  return { id: `fx-${seq}`, track: "fx", event_seq: seq, start_ms: 500,
    duration_ms: 800, payload: { fx: name } };
}

describe("finite presentation cues", () => {
  it.each(["bomb", "rocket", "plane", "alert_one"] as const)(
    "plays %s once without supplementing initial seek history", async (name) => {
      const h = harness(); const clips = [fx(name)];
      h.audio.update(makeFrame(600, {}, clips)); await h.audio.enable(click);
      expect(h.runtime.cue).not.toHaveBeenCalled();
      h.audio.update(makeFrame(400, { seekId: 1 }, clips));
      h.advance(150); h.audio.update(makeFrame(550, { seekId: 1 }, clips));
      await settle(); h.audio.update(makeFrame(550, { seekId: 1 }, clips));
      let expected: string = name;
      if (name === "alert_one") expected = "tick";
      expect(h.runtime.cue).toHaveBeenCalledTimes(1);
      expect(h.runtime.cue).toHaveBeenCalledWith(expected, 0.5, 1);
      h.audio.dispose();
    },
  );

  it("sfx resolves by clip identity without invented payload fields", async () => {
    const h = harness({ resolveSoundEffect: (clip) => {
      if (clip.id === "approved-pass") return "pass";
      return null;
    } });
    const clips: Clip[] = [
      { id: "approved-pass", event_seq: 4, start_ms: 500, duration_ms: 200,
        track: "sfx", payload: { arbitrary: "reserved" } },
      { id: "unapproved", event_seq: 5, start_ms: 500, duration_ms: 200,
        track: "sfx", payload: { src: "https://private.test", volume: 200 } },
    ];
    h.audio.update(makeFrame(400, {}, clips)); await h.audio.enable(click);
    h.advance(150); h.audio.update(makeFrame(550, {}, clips)); await settle();
    expect(h.runtime.cue).toHaveBeenCalledWith("pass", 0.5, 1);
    expect(h.runtime.load).not.toHaveBeenCalled(); h.audio.dispose();
  });

  it("prefers bomb over play for the same event and mute stops every cue", async () => {
    const h = harness(); const clips: Clip[] = [fx("bomb"), {
      id: "play", event_seq: 2, start_ms: 500, duration_ms: 600,
      track: "anim:0", payload: { anim: "play_card" },
    }];
    h.audio.update(makeFrame(400, {}, clips)); await h.audio.enable(click);
    h.advance(150); h.audio.update(makeFrame(550, {}, clips));
    expect(h.runtime.cue).toHaveBeenCalledTimes(1);
    expect(h.runtime.cue).toHaveBeenCalledWith("bomb", 0.5, 1);
    h.audio.mute(); expect(h.handles[0]!.stop).toHaveBeenCalledTimes(1);
    h.audio.dispose();
  });

  it("supports independently disabled effects and stable cue algorithms", async () => {
    const h = harness({ effectsVolume: 0 }); const clips = [fx("rocket")];
    h.audio.update(makeFrame(400, {}, clips)); await h.audio.enable(click);
    h.advance(150); h.audio.update(makeFrame(550, {}, clips));
    expect(h.runtime.cue).not.toHaveBeenCalled(); h.audio.dispose();
    const names: CueName[] = [
      "deal", "play", "pass", "tick", "bomb", "rocket", "plane", "win", "lose",
    ];
    for (const name of names) {
      expect(cueNotes(name)).toEqual(cueNotes(name));
      expect(Math.max(...cueNotes(name).map((note) => note.at + note.duration)))
        .toBeLessThan(0.8);
    }
  });

  it("does not supplement cues on revision, pause or forward seek", async () => {
    const h = harness(); const clips = [fx("bomb")];
    h.audio.update(makeFrame(400, {}, clips)); await h.audio.enable(click);
    h.audio.update(makeFrame(600, { seekId: 1 }, clips));
    h.audio.update(makeFrame(600, { seekId: 1, playing: false }, clips));
    h.audio.update(makeFrame(600, { identity: { gameId: "new", revision: 2 } }, clips));
    expect(h.runtime.cue).not.toHaveBeenCalled(); h.audio.dispose();
  });

  it.each(["play_card", "win", "lose"] as const)(
    "derives the new %s character action", async (anim) => {
      const h = harness(); const clips: Clip[] = [{
        id: `action-${anim}`, event_seq: 4, start_ms: 500, duration_ms: 500,
        track: "anim:0", payload: { anim },
      }];
      h.audio.update(makeFrame(400, {}, clips)); await h.audio.enable(click);
      h.advance(150); h.audio.update(makeFrame(550, {}, clips));
      let cue: CueName = "play";
      if (anim === "win") cue = "win";
      if (anim === "lose") cue = "lose";
      expect(h.runtime.cue).toHaveBeenCalledWith(cue, 0.5, 1); h.audio.dispose();
    },
  );

  it("derives PASS from the existing subtitle contract", async () => {
    const h = harness(); const clips: Clip[] = [{
      id: "pass-voice", event_seq: 6, start_ms: 500, duration_ms: 500,
      track: "subtitle", payload: { seat: 1, text: "要不起" },
    }];
    h.audio.update(makeFrame(400, {}, clips)); await h.audio.enable(click);
    h.advance(150); h.audio.update(makeFrame(550, {}, clips));
    expect(h.runtime.cue).toHaveBeenCalledWith("pass", 0.5, 1); h.audio.dispose();
  });

  it("derives deal only on a new DEALT transition", async () => {
    const h = harness(); const before = makeFrame(0, {}, []);
    const after = makeFrame(50, {}, []);
    h.audio.update(before); await h.audio.enable(click); h.advance(50);
    h.audio.update({ ...after, state: { ...after.state!, overlayClipId: "deal",
      overlay: { ...after.state!.overlay, status: "DEALT" } } });
    expect(h.runtime.cue).toHaveBeenCalledWith("deal", 0.5, 1); h.audio.dispose();
  });
});
