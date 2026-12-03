/** Batched live facts must show committed actions and speech before catching up. */
import { describe, expect, it } from "vitest";
import { ArenaPlayback } from "../../src/arena/view/playback";
import { timeline } from "./test-support";

describe("unseen committed presentation", () => {
  it("shows actions and subtitles from batched next-turn facts", () => {
    let now = 0;
    const player = new ArenaPlayback(() => now);
    player.accept(timeline("3"));
    player.accept(timeline("6"));
    const actions: number[] = [];
    const subtitles: string[] = [];
    for (now = 0; now < 5000; now += 50) {
      player.tick();
      const state = player.getSnapshot().state!;
      actions.push(
        ...state.characters.flatMap((character) => {
          if (character.anim === "play_card") return [character.clip!.event_seq];
          return [];
        }),
      );
      subtitles.push(...state.subtitles.map(({ clip }) => clip.payload.text));
    }
    expect(actions).toContain(4);
    expect(subtitles).toContain("三");
    expect(player.getSnapshot().time).toBe(2600);
  });
  it("returns from replay to an unseen play without jumping to the next turn", () => {
    let now = 0;
    const player = new ArenaPlayback(() => now);
    player.accept(timeline("3"));
    player.seek(100);
    player.accept(timeline("6"));
    player.follow();
    expect(player.getSnapshot().time).toBe(800);
    expect(player.getSnapshot().state?.characters[0].anim).toBe("play_card");
    expect(player.getSnapshot().state?.overlay.hands["0"]).toHaveLength(19);
    now = 250;
    player.tick();
    expect(player.getSnapshot().state?.subtitles[0]?.clip.payload.text).toBe("三");
  });
  it("guards cue boundaries and does not repeat presented actions", () => {
    let now = 0;
    const player = new ArenaPlayback(() => now);
    player.accept(timeline("3"));
    player.accept(timeline("6"));
    now = 10000;
    player.tick();
    expect(player.getSnapshot().state?.subtitles[0]?.clip.event_seq).toBe(4);
    now += 10000;
    player.tick();
    expect(player.getSnapshot().time).toBe(2600);
    player.follow();
    now += 50;
    player.tick();
    expect(player.getSnapshot().time).toBe(2600);
    expect(player.getSnapshot().state?.subtitles).toHaveLength(0);
  });
});
