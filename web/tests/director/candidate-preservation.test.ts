import { createHash } from "node:crypto";
import { describe, expect, it } from "vitest";
import { candidate, candidateSetup, envelope, otherGame } from "./candidate-test-support";
import { canPublish } from "../../src/director/session/publication";
import { sample } from "./test-support";
import { TestAdapter, TestClock } from "./test-support";
import { DirectorController } from "../../src/director/session/controller";

const game = sample.timeline.game_id;
describe("complete candidates survive publication version changes", () => {
  it("backs up an explicit original-file restoration even when no prior candidate exists", async () => {
    const a = new TestAdapter(), c = new DirectorController(new TestClock());
    try {
      await c.connect(a); await c.load(game);
      sample.document.edits.forEach((edit) => c.add(edit)); await c.save();
      expect(c.snapshot().retainedCandidate).toBeNull();
      a.current = envelope(3); await c.reload();
      expect(c.snapshot().recoveryFile).toEqual(sample.document);
      c.restoreRecovery();
      expect(c.snapshot().retainedCandidate).toEqual({ ...sample.document, base_rev: 3 });
      a.current = envelope(4); await c.reload();
      expect(c.snapshot().retainedCandidate).toEqual({ ...sample.document, base_rev: 3 });
      expect(c.snapshot().draft).toEqual({ base_rev: 4, edits: [] });
      expect(a.save).toHaveBeenCalledTimes(1);
    } finally { c.dispose(); }
  });
  it.each(["uncertain", "pending"] as const)(
    "keeps seven edits and base2 separate from the original six after %s and GET3",
    async (outcome) => {
      const h = await candidateSetup(outcome);
      try {
        if (outcome === "pending") { h.put.resolve(2); await h.saving; }
        h.timelines.set(game, envelope(3)); await h.controller.reload();
        const state = h.controller.snapshot();
        expect(state.retainedCandidate).toEqual(candidate);
        expect(state.recoveryFile).toEqual(sample.document);
        expect(state).toMatchObject({
          timeline: { rev: 3 }, draft: { base_rev: 3, edits: [] },
          dirty: false, documentKnown: false, editable: false, savedFile: null,
        });
        expect(state.publicationBarrier?.phase).toBe(
          outcome === "pending" ? undefined : "uncertain",
        );
        expect(canPublish(state)).toBe(false);
        await h.controller.save(); expect(h.adapter.save).toHaveBeenCalledTimes(1);
        expect(Object.isFrozen(state.retainedCandidate?.edits)).toBe(true);
      } finally { h.controller.dispose(); }
    },
  );
  it("retains the same candidate through equal/forward/expired reads and late ACK", async () => {
    const h = await candidateSetup("pending");
    try {
      await h.controller.reload();
      expect(h.controller.snapshot().draft).toEqual(candidate);
      h.timelines.set(game, envelope(3)); await h.controller.reload();
      h.timelines.set(game, envelope(2)); await h.controller.reload();
      expect(h.controller.snapshot().timeline?.rev).toBe(3);
      expect(h.controller.snapshot().error).toContain("旧版本");
      h.put.resolve(2); await h.saving;
      h.timelines.set(game, envelope(4)); await h.controller.reload();
      expect(h.controller.snapshot().publicationBarrier).toBeNull();
      expect(h.controller.snapshot().retainedCandidate).toEqual(candidate);
      expect(h.controller.snapshot().savedFile).toBeNull();
      await h.controller.reload();
      expect(h.controller.snapshot().retainedCandidate?.base_rev).toBe(2);
    } finally { h.controller.dispose(); }
  });
  it.each(["same", "other", "reconnect"])(
    "keeps candidates and originals per game through %s without automatic loading",
    async (boundary) => {
      const h = await candidateSetup("uncertain");
      try {
        h.timelines.set(game, envelope(3)); await h.controller.reload();
        if (boundary === "other") {
          await h.controller.load(otherGame);
          h.controller.add({ op: "add_marker", event_seq: 4, label: "only other" });
          expect(h.controller.snapshot().retainedCandidate?.edits).toHaveLength(1);
        }
        if (boundary === "reconnect") {
          h.controller.disconnect(); await h.controller.connect(h.adapter);
        }
        await h.controller.load(game);
        expect(h.controller.snapshot().retainedCandidate).toEqual(candidate);
        expect(h.controller.snapshot().recoveryFile).toEqual(sample.document);
        expect(h.controller.snapshot().draft).toEqual({ base_rev: 3, edits: [] });
        expect(h.controller.snapshot().documentKnown).toBe(false);
        if (boundary === "other") {
          await h.controller.load(otherGame);
          expect(h.controller.snapshot().retainedCandidate).toEqual({
            base_rev: 1, edits: [{ op: "add_marker", event_seq: 4, label: "only other" }],
          });
          expect(h.controller.snapshot().recoveryFile).toBeNull();
        }
        expect(h.adapter.save).toHaveBeenCalledTimes(1);
      } finally { h.controller.dispose(); }
    },
  );
  it("requires explicit current-base loading and can restore original six without losing seven", async () => {
    const h = await candidateSetup("uncertain");
    try {
      h.timelines.set(game, envelope(4)); await h.controller.reload();
      h.controller.restoreRecovery();
      expect(h.controller.snapshot().draft).toEqual({ ...sample.document, base_rev: 4 });
      expect(h.controller.snapshot().retainedCandidate).toEqual(candidate);
      h.controller.restoreCandidate();
      expect(h.controller.snapshot().draft).toEqual({ ...candidate, base_rev: 4 });
      expect(h.controller.snapshot().retainedCandidate?.base_rev).toBe(2);
      expect(h.controller.snapshot().recoveryFile?.edits).toHaveLength(6);
      expect(h.controller.snapshot().notice).toContain("显式");
      expect(canPublish(h.controller.snapshot())).toBe(false);
      await h.controller.save(); expect(h.adapter.save).toHaveBeenCalledTimes(1);
    } finally { h.controller.dispose(); }
  });
  it("keeps a deliberately new candidate rather than letting a late attempt replace it", async () => {
    const h = await candidateSetup("pending");
    try {
      h.timelines.set(game, envelope(3)); await h.controller.reload();
      const newer = { base_rev: 3, edits: [...candidate.edits, {
        op: "add_marker" as const, event_seq: 4, label: "explicit newer candidate",
      }] };
      h.controller.importFile(JSON.stringify(newer));
      h.put.resolve(2); await h.saving;
      h.timelines.set(game, envelope(4)); await h.controller.reload();
      expect(h.controller.snapshot().retainedCandidate).toEqual(newer);
      expect(h.controller.snapshot().recoveryFile).toEqual(sample.document);
      expect(h.controller.snapshot().draft).toEqual({ base_rev: 4, edits: [] });
      expect(h.controller.snapshot().publicationBarrier).toBeNull();
      expect(h.controller.snapshot().documentKnown).toBe(false);
    } finally { h.controller.dispose(); }
  });
  it("protects a normal unsent candidate from an external publication too", async () => {
    const h = await candidateSetup("uncertain");
    try {
      await h.controller.load(otherGame);
      h.controller.add({ op: "add_marker", event_seq: 4, label: "never sent" });
      h.timelines.set(otherGame, envelope(3, otherGame)); await h.controller.reload();
      expect(h.controller.snapshot().retainedCandidate).toEqual({
        base_rev: 1, edits: [{ op: "add_marker", event_seq: 4, label: "never sent" }],
      });
      expect(h.controller.snapshot().savedFile).toBeNull();
      expect(h.controller.snapshot().documentKnown).toBe(false);
      expect(createHash("sha256").update(sample.jsonl).digest("hex")).toBe(sample.hash);
      expect(h.adapter.save).toHaveBeenCalledTimes(1);
    } finally { h.controller.dispose(); }
  });
});
