import { expect, it } from "vitest";
import { ShowmatchFacts } from "../../src/showmatch/session/facts";
import { live, lockedLive } from "./test-support";
it("accepts fresh metadata at the same cursor and deeply detaches facts", () => {
  const facts = new ShowmatchFacts();
  const input = live();
  const before = facts.accept(input, null);
  const next = facts.accept(live({ calls: 4, cost_usd: "0.5", status: "paused",
    thinking_physical_seat: 2, error: "metadata notice" }), before);
  expect(next.calls).toBe(4);
  expect(Object.isFrozen(next.timeline?.segments)).toBe(true);
  input.roster[0].display_name = "mutated";
  expect(before.roster[0].display_name).not.toBe("mutated");
  expect(next.status).toBe("paused");
  expect(next.error).toBe("metadata notice");
});
it.each(["journal", "engine", "engine-null", "same-content", "roster", "mapping",
  "extra-action",
  "removed", "payload"])("rejects contradictory prefix %s", (damage) => {
  const facts = new ShowmatchFacts();
  const before = facts.accept(live(), null);
  const incoming = live();
  if (damage === "journal") incoming.cursor!.journal_seq--;
  if (damage === "engine") incoming.cursor!.engine_seq = 0;
  if (damage === "engine-null") incoming.cursor!.engine_seq = null;
  if (damage === "same-content") incoming.bid_view!.decision_id++;
  if (damage === "roster") incoming.roster[0].display_name = "changed";
  if (damage === "mapping") incoming.engine_to_physical = [0, 1, 2];
  const bid = incoming.timeline!.segments[0]!;
  if (bid.kind !== "bid") throw new Error("Missing bid");
  if (damage === "removed") bid.clips = bid.clips.filter((clip) =>
    clip.track !== "bid.action");
  if (damage === "extra-action") bid.clips.push({ id: "new-at-same-cursor",
    source: { stream: "bid", seq: incoming.cursor!.journal_seq },
    track: "bid.action", start_ms: 0, duration_ms: 600,
    payload: { physical_seat: 0, action: "no_call" } });
  if (damage === "payload") {
    const action = bid.clips.find((clip) => clip.track === "bid.action")!;
    if (action.track === "bid.action") action.payload.action = "no_call";
  }
  expect(() => facts.accept(incoming, before)).toThrow();
});
it("accepts either cursor advancing under fixed rev without dropping metrics", () => {
  const facts = new ShowmatchFacts();
  const before = facts.accept(live(), null);
  const next = live({ cursor: { journal_seq: before.cursor!.journal_seq + 1,
    engine_seq: before.cursor!.engine_seq }, calls: 3 });
  expect(facts.accept(next, before).calls).toBe(3);
});
it("retains the confirmed timeline on an explicit bridge error", () => {
  const facts = new ShowmatchFacts();
  const before = facts.accept(live(), null);
  const incoming = live({ timeline: null, error: "bridge unconfirmed" });
  const next = facts.accept(incoming, before);
  expect(next.timeline).toEqual(before.timeline);
  expect(next.error).toBe("bridge unconfirmed");
});
it.each(["bottom", "remove", "shorten"])(
  "rejects same-cursor rendering edits: %s", (damage) => {
    const facts = new ShowmatchFacts();
    const before = facts.accept(live(), null);
    const incoming = live();
    const bid = incoming.timeline!.segments[0];
    if (bid.kind !== "bid") throw new Error("Missing bid");
    const terminal = bid.clips.find((clip) => clip.track === "bid.overlay"
      && clip.duration_ms === 0)!;
    if (terminal.track !== "bid.overlay") throw new Error("Missing final overlay");
    if (damage === "bottom") terminal.payload.bottom_cards = "345";
    if (damage === "remove") bid.clips = bid.clips.filter((clip) => clip !== terminal);
    if (damage === "shorten")
      bid.clips.find((clip) => clip.track === "bid.action")!.duration_ms = 1;
    expect(() => facts.accept(incoming, before)).toThrow();
    expect(before.timeline!.segments[0]).toEqual(live().timeline!.segments[0]);
  });
it("accepts a new journal source replacing the final zero-length snapshot", () => {
  const facts = new ShowmatchFacts();
  const before = facts.accept(live(), null);
  const incoming = live();
  const bid = incoming.timeline!.segments[0];
  if (bid.kind !== "bid") throw new Error("Missing bid");
  const terminal = bid.clips.find((clip) => clip.duration_ms === 0)!;
  incoming.cursor!.journal_seq++;
  terminal.source.seq = incoming.cursor!.journal_seq;
  terminal.id = `b${terminal.source.seq}:overlay`;
  expect(facts.accept(incoming, before).cursor).toEqual(incoming.cursor);
});
it.each(["same-source", "renamed-source", "missing-successor", "other-stream"])(
  "rejects an illegal final-snapshot successor: %s", (damage) => {
    const facts = new ShowmatchFacts();
    const before = facts.accept(live(), null);
    const incoming = live();
    const bid = incoming.timeline!.segments[0];
    if (bid.kind !== "bid") throw new Error("Missing bid");
    const terminal = bid.clips.find((clip) => clip.track === "bid.overlay"
      && clip.duration_ms === 0)!;
    incoming.cursor!.journal_seq++;
    if (damage === "same-source" && terminal.track === "bid.overlay")
      terminal.payload.bottom_cards = "345";
    else if (damage === "renamed-source") terminal.id = "renamed-same-source";
    else bid.clips = bid.clips.filter((clip) => clip !== terminal);
    if (damage === "other-stream") {
      incoming.cursor!.journal_seq--;
      incoming.cursor!.engine_seq!++;
    }
    expect(() => facts.accept(incoming, before)).toThrow();
  });
it.each(["same-cursor", "revision", "journal"])(
  "freezes the consumed roster under %s", (change) => {
    const facts = new ShowmatchFacts();
    const before = facts.accept(live(), null);
    const incoming = live();
    incoming.roster[0].display_name = "CHANGED";
    incoming.roster[0].provider = "random_bot";
    incoming.timeline!.roster = structuredClone(incoming.roster);
    if (change === "revision") incoming.timeline!.rev!++;
    if (change === "journal") incoming.cursor!.journal_seq++;
    expect(() => facts.accept(incoming, before)).toThrow();
    expect(before.timeline!.roster[0].display_name).toBe("deepseek");
  });
it("accepts a revision-only refresh when all rendering facts remain identical", () => {
  const facts = new ShowmatchFacts();
  const before = facts.accept(live(), null);
  const incoming = live(); incoming.timeline!.rev!++;
  expect(facts.accept(incoming, before).timeline?.rev).toBe(incoming.timeline!.rev);
});
it.each(["same-cursor", "revision", "journal"])(
  "rejects a nested-only roster rewrite under %s", (change) => {
    const facts = new ShowmatchFacts();
    const before = facts.accept(live(), null);
    const incoming = live();
    incoming.timeline!.roster[0].display_name = "CHANGED";
    incoming.timeline!.roster[0].provider = "random_bot";
    if (change === "revision") incoming.timeline!.rev!++;
    if (change !== "same-cursor") incoming.cursor!.journal_seq++;
    expect(() => facts.accept(incoming, before)).toThrow();
    expect(before.timeline!.roster[0]).toEqual(live().timeline!.roster[0]);
  });
it.each(["revision", "journal", "engine"])(
  "keeps an established nested mapping fixed under %s", (change) => {
    const facts = new ShowmatchFacts();
    const before = facts.accept(live(), null);
    const incoming = live();
    incoming.engine_to_physical = [1, 0, 2];
    const play = incoming.timeline!.segments[1];
    if (play?.kind !== "play") throw new Error("Missing play");
    play.engine_to_physical = [1, 0, 2];
    if (change === "revision") incoming.timeline!.rev!++;
    if (change === "journal") incoming.cursor!.journal_seq++;
    if (change === "engine") incoming.cursor!.engine_seq!++;
    expect(() => facts.accept(incoming, before)).toThrow();
  });
it("accepts the first play segment with its frozen physical identities", () => {
  const facts = new ShowmatchFacts();
  const before = facts.accept(lockedLive(), null);
  expect(facts.accept(live(), before).timeline?.segments[1]?.kind).toBe("play");
});
it("rejects a conflicting mapping when the play segment first appears", () => {
  const facts = new ShowmatchFacts();
  const before = facts.accept(lockedLive(), null);
  const incoming = live();
  const play = incoming.timeline!.segments[1];
  if (play?.kind !== "play") throw new Error("Missing play");
  play.engine_to_physical = [0, 1, 2];
  expect(() => facts.accept(incoming, before)).toThrow();
  expect(before.timeline?.segments).toHaveLength(1);
});
