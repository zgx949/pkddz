/** Rank matching, concrete provenance and seek reversal fail closed. */
import { describe, expect, it } from "vitest";
import { buildHudFacts } from "../../src/arena/view/hud-facts";
import { hudFixture, hudView } from "./hud-facts.test-support";
import { matchesHand } from "../../src/table/cards/card-model";

describe("concrete spectator HUD facts", () => {
  it.each(["base", "finished", "suspended", "visible_resume", "zero_dealt"])(
    "%s reconstructs every real overlay and the complete 54-card deck",
    (name) => {
      const { fixture, live } = hudFixture(name);
      const before = JSON.stringify(live);
      const clips = fixture.timeline.clips.filter((clip) => clip.track === "overlay");
      clips.forEach((clip) => {
        const view = hudView(fixture.timeline, clip.start_ms);
        const facts = buildHudFacts(view, live);
        if (view.state!.overlay.status === "CREATED") {
          expect(facts.cardIdsBySeat).toBeUndefined();
          return;
        }
        expect(facts.cardIdsBySeat, `seq ${clip.event_seq}`).toBeDefined();
        Object.entries(facts.cardIdsBySeat!).forEach(([seat, ids]) => {
          expect(
            matchesHand(ids, view.state!.overlay.hands[seat as "0" | "1" | "2"]),
          ).toBe(true);
        });
        const last = view.state!.overlay.last_move;
        if (last)
          expect(matchesHand(facts.lastMoveCardIds!, last.move.text)).toBe(true);
      });
      expect(JSON.stringify(live)).toBe(before);
    },
  );
  it("recovers already played cards for historical seek without using latest hands",
    () => {
    const { fixture, live } = hudFixture();
    const clips = fixture.timeline.clips.filter((clip) => clip.track === "overlay");
    const first = clips[0]!;
    const historical = buildHudFacts(hudView(fixture.timeline, first.start_ms), live);
    expect(Object.values(historical.cardIdsBySeat!).flat()).toHaveLength(54);
    const forward = clips.map((clip) =>
      buildHudFacts(hudView(fixture.timeline, clip.start_ms), live),
    );
    const backwards = [...clips]
      .reverse()
      .map((clip) => buildHudFacts(hudView(fixture.timeline, clip.start_ms), live))
      .reverse();
    expect(backwards).toEqual(forward);
  });
  it("preserves one PASS's source and clears it after the second PASS", () => {
    const { fixture, live } = hudFixture();
    const passes = fixture.events.filter(
      (event) => event.type === "ActionPlayed" && event.payload.move.kind === "pass",
    );
    expect(passes.length).toBeGreaterThanOrEqual(2);
    const ids = passes.slice(0, 2).map((event) => {
      const clip = fixture.timeline.clips.find(
        (item) => item.track === "overlay" && item.event_seq === event.seq,
      )!;
      return buildHudFacts(hudView(fixture.timeline, clip.start_ms), live)
        .lastMoveCardIds;
    });
    expect(ids[0]).toEqual([0]);
    expect(ids[1]).toBeNull();
  });
  it.each(["wrong-rank", "duplicate", "missing-action", "wrong-source", "bad-id"])(
    "%s suppresses all hand/move suits rather than inventing evidence",
    (error) => {
      const { fixture, live } = hudFixture();
      const clip = fixture.timeline.clips.find(
        (item) => item.track === "overlay" && item.payload.last_move,
      )!;
      const view = hudView(fixture.timeline, clip.start_ms);
      if (error === "wrong-rank") live.state.hands!["0"]![0] = 53;
      if (error === "duplicate")
        live.state.hands!["1"]![0] = live.state.hands!["0"]![0]!;
      if (error === "missing-action") live.state.history = [];
      if (error === "bad-id") live.state.hands!["0"]![0] = 54;
      if (error === "wrong-source") {
        const entry = live.state.history[0]!;
        (entry.payload as Record<string, unknown>).seat = 1;
      }
      const facts = buildHudFacts(view, live);
      expect(facts.cardIdsBySeat).toBeUndefined();
      expect(facts.lastMoveCardIds).toBeUndefined();
    },
  );
  it("handles absent referee, mismatched games, missing bottom and CREATED safely",
    () => {
    const { fixture, live } = hudFixture();
    const view = hudView(fixture.timeline, 0);
    expect(buildHudFacts(view, null).cardIdsBySeat).toBeUndefined();
    expect(
      buildHudFacts(view, { ...live, game_id: "other" }).bottomCards,
    ).toBeUndefined();
    live.state.bottom_cards = [0, 0, 55];
    expect(buildHudFacts(view, live).bottomCards).toBeNull();
    const created = hudFixture("zero_dealt");
    const empty = structuredClone(view);
    empty.state = {
      ...empty.state!,
      overlay: { ...empty.state!.overlay, status: "CREATED" },
    };
    expect(buildHudFacts(empty, created.live).bottomCards).toBeNull();
  });
  it("uses the historical source when a later action plays the same rank", () => {
    const { fixture, live } = hudFixture();
    const clip = fixture.timeline.clips.find((item) =>
      item.track === "overlay" && item.payload.last_move)!;
    const later = structuredClone(live.state.history[0]!);
    later.seq = ++live.seq;
    const payload = later.payload as Record<string, unknown>;
    payload.card_ids = [1];
    live.state.history.push(later);
    live.state.hands!["0"] = live.state.hands!["0"]!.filter((id) => id !== 1);
    const facts = buildHudFacts(hudView(fixture.timeline, clip.start_ms), live);
    expect(facts.lastMoveCardIds).toEqual([0]);
    expect(facts.cardIdsBySeat?.["0"]).toContain(1);
  });
  it("rejects a wrong last-move seat even when every hand rank matches", () => {
    const { fixture, live } = hudFixture();
    const clip = fixture.timeline.clips.find((item) =>
      item.track === "overlay" && item.payload.last_move)!;
    const view = hudView(fixture.timeline, clip.start_ms);
    view.state = { ...view.state!, overlay: { ...view.state!.overlay,
      last_move: { ...view.state!.overlay.last_move!, seat: 1 } } };
    const facts = buildHudFacts(view, live);
    expect(facts.cardIdsBySeat).toBeUndefined();
    expect(facts.lastMoveCardIds).toBeUndefined();
  });

});
