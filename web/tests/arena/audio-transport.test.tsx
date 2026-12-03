/** Public transport commands feed the real hook without poll-created seeks. */
import { act, cleanup } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { settle } from "../audio/test-support";
import { audioHarness, audioTimeline } from "./arena-audio.test-support";
import { ArenaPlayback } from "../../src/arena/view/playback";
import { arenaAudioFrame } from "../../src/arena/view/use-arena-audio";
import { timeline } from "./test-support";

afterEach(cleanup);
describe("fixed audible Arena transport", () => {
  it.each(["clone", "extension"])("keeps frame elapsed across %s polls", (kind) => {
    let now = 0;
    const player = new ArenaPlayback(() => now);
    player.audioSync(true); player.accept(audioTimeline());
    now = 90; player.tick();
    expect(player.getSnapshot().time).toBe(90);
    const incoming = audioTimeline();
    if (kind === "extension") {
      incoming.duration_ms += 1000;
      incoming.clips.find((clip) => clip.track === "overlay")!.duration_ms += 1000;
    }
    now = 100; player.accept(incoming);
    now = 110; player.tick();
    expect(player.getSnapshot().time).toBe(110);
    expect(player.getSnapshot().seekCommandId).toBe(0);
  });
  it.each([0.5, 1, 2, 4])("keeps source offsets and picture at %sx", async (rate) => {
    const h = audioHarness();
    act(() => h.player.speed(rate));
    expect(h.result.current.view.presentationRate).toBe(8);
    await h.enable();
    expect(h.result.current.view.presentationRate).toBe(rate);
    expect(h.requests).toHaveLength(1);
    expect(h.requests[0]).toMatchObject({ rate, offset: 0, duration: 2.7 });
    h.advance(100);
    expect(h.result.current.view.time).toBe(100 * rate);
    expect(h.runtime.load).toHaveBeenCalledTimes(1);
    act(() => h.player.seek(600));
    expect(h.handles[0]!.stop).toHaveBeenCalledOnce();
    act(() => h.player.toggle());
    await act(settle);
    expect(h.requests[1]).toMatchObject({ rate, offset: 0.6, duration: 2.1 });
    h.advance(100);
    expect(h.result.current.view.time).toBe(600 + 100 * rate);
    expect(h.requests[1]!.duration / rate).toBeCloseTo(2.1 / rate);
    expect(h.factory).toHaveBeenCalledOnce();
  });
  it("gates unlock until fixed policy, and never treats a poll as a seek", async () => {
    const h = audioHarness();
    expect(h.requests).toHaveLength(0);
    await act(() => h.result.current.audio.enable({ type: "click", isTrusted: false }));
    expect(h.factory).not.toHaveBeenCalled();
    await h.enable();
    h.advance(50);
    act(() => h.player.accept(structuredClone(h.player.getSnapshot().timeline)));
    const extended = audioTimeline(14000);
    act(() => h.player.accept(extended));
    h.advance(50);
    expect(h.result.current.view.time).toBe(100);
    expect(h.result.current.view.seekCommandId).toBe(0);
    expect(h.runtime.load).toHaveBeenCalledTimes(1);
    expect(h.requests).toHaveLength(1);
  });
  it("counts same-time seeks and follow, isolating revision and game identities",
    async () => {
      const h = audioHarness(); await h.enable();
      act(() => { h.player.seek(0); h.player.toggle(); });
      await act(settle);
      expect(h.result.current.view.seekCommandId).toBe(1);
      expect(h.runtime.load).toHaveBeenCalledTimes(1);
      act(() => { h.player.seek(0); h.player.toggle(); });
      await act(settle);
      expect(h.result.current.view.seekCommandId).toBe(2);
      expect(h.runtime.load).toHaveBeenCalledTimes(1);
      act(() => h.player.follow()); await act(settle);
      expect(h.result.current.view.seekCommandId).toBe(3);
      expect(h.runtime.load).toHaveBeenCalledTimes(1);
      const next = audioTimeline(); next.rev++;
      act(() => h.player.accept(next)); await act(settle);
      expect(h.runtime.load).toHaveBeenCalledTimes(1);
      const other = structuredClone(next); other.game_id = "new-game";
      act(() => h.player.accept(other)); await act(settle);
      expect(h.runtime.load).toHaveBeenCalledTimes(1);
      expect(h.result.current.view.seekCommandId).toBe(3);
    });
  it("resets only for effective speed changes and returns to silent catchup",
    async () => {
      const h = audioHarness(); await h.enable();
      act(() => h.player.speed(1)); await act(settle);
      expect(h.runtime.load).toHaveBeenCalledTimes(1);
      act(() => h.player.speed(2)); await act(settle);
      expect(h.runtime.load).toHaveBeenCalledTimes(1);
      expect(h.requests[1]!.rate).toBe(2);
      act(() => h.result.current.audio.mute());
      expect(h.result.current.view.presentationRate).toBe(8);
      expect(h.runtime.close).toHaveBeenCalledOnce();
      expect(h.handles.every((handle) => vi.mocked(handle.stop).mock.calls.length))
        .toBe(true);
    });
  it("keeps F1 batched actions and subtitles visible under fixed audio policy", () => {
    let now = 0;
    const player = new ArenaPlayback(() => now); player.audioSync(true);
    player.accept(timeline("3")); player.accept(timeline("6"));
    now = 10000; player.tick();
    expect(player.getSnapshot().state?.characters[0].clip?.event_seq).toBe(4);
    now += 10000; player.tick();
    expect(player.getSnapshot().state?.subtitles[0]?.clip.event_seq).toBe(4);
    expect(player.getSnapshot().presentationRate).toBe(1);
    now += 10000; player.tick();
    expect(player.getSnapshot().time).toBe(2600);
  });
  it("uses stable empty identity and null state without an invalid zero rate", () => {
    const player = new ArenaPlayback(() => 0);
    const first = arenaAudioFrame(player.getSnapshot(), true);
    const next = arenaAudioFrame(player.getSnapshot(), false);
    expect(first.identity).toBe(next.identity);
    expect(first).toMatchObject({ state: null, playing: false, rate: 1, seekId: 0 });
  });
});
