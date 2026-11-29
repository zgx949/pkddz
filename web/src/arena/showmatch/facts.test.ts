import { expect, it } from "vitest";
import { ShowmatchFacts } from "./facts";
import { live } from "./test-support";
it("accepts fresh metadata at the same cursor and deeply detaches facts", () => {
  const facts = new ShowmatchFacts();
  const input = live();
  const before = facts.accept(input, null);
  const next = facts.accept(live({ calls: 4, cost_usd: "0.5" }), before);
  expect(next.calls).toBe(4);
  expect(Object.isFrozen(next.timeline?.segments)).toBe(true);
  input.roster[0].display_name = "mutated";
  expect(before.roster[0].display_name).not.toBe("mutated");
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
