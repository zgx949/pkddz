import { chibiFor } from "../../src/stage/characters/chibi-assets";
/** All profile/physical-seat combinations reuse the exact frozen inline waves. */
import { describe, expect, it } from "vitest";
import { bidVoicePath } from "../../src/audio/bidding/bid-voices";
import { readShowmatchAudio } from "../../src/audio/bidding/bid-media";
describe("snapshot-selected bid profiles", () => {
  it.each([0, 1, 2])("maps any approved voice onto physical seat %i", async (seat) => {
    const profiles = ["playful", "tvb", "sichuan"];
    for (const [group, profile] of profiles.entries()) {
      const selected = ["playful", "playful", "playful"]; selected[seat] = profile;
      for (const action of ["call", "no_call", "rob", "no_rob"]) {
        const path = bidVoicePath(seat, action, selected);
        const signal = new AbortController().signal;
        expect(new Uint8Array(await readShowmatchAudio(path, signal))).toEqual(
          new Uint8Array(await readShowmatchAudio(`bid:${group}:${action}`, signal)));
      }
    }
  });
  it("keeps old requests fixed and rejects an unknown profile", () => {
    expect(bidVoicePath(2, "call")).toBe("bid:2:call");
    expect(() => bidVoicePath(1, "call", ["playful", "unapproved", "tvb"])).toThrow();
  });
});


it("keeps a renamed classic model's portrait tied to its real participant identity", () => {
  expect(chibiFor({ seat: 0, agent_id: "arena-0-deepseek", display_name: "武侠掌柜", character: "local", voice: "" })).toBe("deepseek");
  expect(chibiFor({ seat: 1, agent_id: "arena-1-greedy_bot", display_name: "Claude", character: "local", voice: "" })).toBe("bot");
});
