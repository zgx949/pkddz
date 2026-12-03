import { describe, expect, it } from "vitest";
import { createHash } from "node:crypto";
import type { OverrideFile } from "../../src/shared/types";
import { DirectorController } from "../../src/director/session/controller";
import { DirectorError } from "../../src/director/editor/contracts";
import { canPublish } from "../../src/director/session/publication";
import { deferred, sample, TestAdapter, TestClock } from "./test-support";

const game = sample.timeline.game_id;
async function setup() {
  const adapter = new TestAdapter();
  adapter.events.mockImplementation(async (id) =>
    sample.events.map((event) => ({ ...event, game_id: id })),
  );
  adapter.timeline.mockImplementation(async (id) => ({
    ...structuredClone(adapter.current), game_id: id,
  }));
  const controller = new DirectorController(new TestClock());
  await controller.connect(adapter);
  await controller.load(game);
  sample.document.edits.forEach((edit) => controller.add(edit));
  return { controller, adapter };
}
async function assertLocked(controller: DirectorController, adapter: TestAdapter) {
  expect(controller.snapshot().publicationBarrier).not.toBeNull();
  expect(controller.snapshot().editable).toBe(false);
  expect(canPublish(controller.snapshot())).toBe(false);
  controller.replaceEmpty();
  controller.importFile(JSON.stringify(sample.document));
  controller.remove(0);
  await controller.save();
  expect(adapter.save).toHaveBeenCalledTimes(1);
}
describe("F1 request termination across page lifecycle boundaries", () => {
  it.each(["same", "away-back", "disconnect-reconnect"])(
    "retains the uncertain per-game barrier through %s and old GET",
    async (boundary) => {
      const { controller: c, adapter: a } = await setup();
      a.save.mockRejectedValue(new DirectorError("unknown", "uncertain"));
      try {
        await c.save();
        if (boundary === "away-back") await c.load("other");
        if (boundary === "disconnect-reconnect") {
          c.disconnect();
          await c.connect(a);
        }
        await c.load(game);
        await c.reload();
        await assertLocked(c, a);
        expect(c.snapshot().recoveryFile).toEqual(sample.document);
      } finally { c.dispose(); }
    },
  );
  it("keeps document provenance separate from termination after newer GET/import", async () => {
    const { controller: c, adapter: a } = await setup();
    a.save.mockRejectedValue(new Error("lost response"));
    try {
      await c.save();
      a.current = sample.combined;
      await c.reload();
      c.restoreRecovery();
      expect(c.snapshot().documentKnown).toBe(true);
      expect(c.snapshot().draft).toEqual({ ...sample.document, base_rev: 2 });
      c.replaceEmpty();
      await assertLocked(c, a);
      expect(c.snapshot().recoveryFile).toEqual(sample.document);
    } finally { c.dispose(); }
  });
  it.each(["same", "away-back", "disconnect-reconnect"])(
    "retains ACK2 and rejects GET1 through %s until a matching fresh GET",
    async (boundary) => {
      const { controller: c, adapter: a } = await setup();
      a.save.mockResolvedValue(2);
      try {
        await c.save(); // ACK2, but the verification GET still returns rev1.
        if (boundary === "away-back") await c.load("other");
        if (boundary === "disconnect-reconnect") {
          c.disconnect(); await c.connect(a);
        }
        if (boundary !== "same") await c.load(game);
        await c.reload();
        expect(c.snapshot().error).toContain("已确认发布版本");
        await assertLocked(c, a);
        expect(c.snapshot().publicationBarrier?.confirmedRev).toBe(2);
        a.current = sample.combined;
        await c.reload();
        expect(c.snapshot().publicationBarrier).toBeNull();
        expect(c.snapshot().documentKnown).toBe(boundary === "same");
        expect(a.save).toHaveBeenCalledTimes(1);
      } finally { c.dispose(); }
    },
  );
  it.each(["ack", "unpublished", "uncertain"])(
    "settles a late %s only for the original game and protects another draft",
    async (outcome) => {
      const { controller: c, adapter: a } = await setup();
      const pending = deferred<number>();
      a.save.mockReturnValueOnce(pending.promise);
      try {
        const saving = c.save();
        await c.load("other");
        c.add({ op: "add_marker", event_seq: 4, label: "new draft" });
        const other = structuredClone(c.snapshot());
        if (outcome === "ack") pending.resolve(2);
        else pending.reject(new DirectorError(outcome, outcome === "unpublished" ? "unpublished" : "uncertain"));
        await saving;
        expect(c.snapshot()).toEqual(other);
        if (outcome === "ack") a.current = sample.combined;
        await c.load(game);
        expect(c.snapshot().documentKnown).toBe(outcome === "unpublished");
        expect(c.snapshot().publicationBarrier !== null).toBe(outcome === "uncertain");
        expect(c.snapshot().savedFile).toBeNull();
        expect(a.save).toHaveBeenCalledTimes(1);
      } finally { c.dispose(); }
    },
  );
  it("does not adopt a late ACK as the current complete document after same-game load", async () => {
    const { controller: c, adapter: a } = await setup();
    const pending = deferred<number>();
    a.save.mockReturnValueOnce(pending.promise);
    try {
      const saving = c.save();
      await c.load(game);
      const placeholder = structuredClone(c.snapshot().draft);
      pending.resolve(2); await saving;
      expect(c.snapshot().draft).toEqual(placeholder);
      expect(c.snapshot().documentKnown).toBe(false);
      expect(c.snapshot().publicationBarrier?.confirmedRev).toBe(2);
      a.current = sample.combined; await c.reload();
      expect(c.snapshot().publicationBarrier).toBeNull();
      expect(c.snapshot().savedFile).toBeNull();
      expect(c.snapshot().documentKnown).toBe(false);
      expect(c.snapshot().recoveryFile).toEqual(sample.document);
    } finally { c.dispose(); }
  });
  it("does not let an older verification failure settle a newer attempt", async () => {
    const { controller: c, adapter: a } = await setup();
    const oldGet = deferred<typeof sample.timeline>();
    const entered = deferred<void>();
    const nextPut = deferred<number>();
    a.save.mockResolvedValueOnce(2).mockReturnValueOnce(nextPut.promise);
    a.timeline.mockImplementationOnce(async () => {
      entered.resolve(); return oldGet.promise;
    });
    try {
      const first = c.save(); await entered.promise;
      a.current = sample.combined;
      await c.load(game);
      c.importFile(JSON.stringify({ ...sample.document, base_rev: 2 }));
      const second = c.save();
      const current = structuredClone(c.snapshot());
      oldGet.reject(new Error("late old verification failed")); await first;
      expect(c.snapshot()).toEqual(current);
      expect(c.snapshot().publicationBarrier?.phase).toBe("sending");
      nextPut.reject(new DirectorError("unpublished", "unpublished")); await second;
      expect(c.snapshot().publicationBarrier).toBeNull();
      expect(c.snapshot().draft?.base_rev).toBe(2);
      expect(a.save).toHaveBeenCalledTimes(2);
    } finally { c.dispose(); }
  });
  it("retains a new explicit candidate through a late ACK and matching GET", async () => {
    const { controller: c, adapter: a } = await setup();
    const pending = deferred<number>();
    a.save.mockReturnValueOnce(pending.promise);
    try {
      const saving = c.save(); await c.load(game);
      a.current = sample.combined; await c.reload();
      const candidate: OverrideFile = {
        base_rev: 2,
        edits: [...sample.document.edits, {
          op: "add_marker", event_seq: 4, label: "new explicit candidate",
        }],
      };
      c.importFile(JSON.stringify(candidate));
      pending.resolve(2); await saving;
      expect(c.snapshot().draft).toEqual(candidate);
      await c.reload();
      expect(c.snapshot().draft).toEqual(candidate);
      expect(c.snapshot()).toMatchObject({
        documentKnown: true, editable: true, dirty: true,
        savedFile: null, publicationBarrier: null,
      });
      expect(c.snapshot().notice).not.toContain("已保存");
      expect(c.snapshot().recoveryFile).toEqual(sample.document);
      expect(a.save).toHaveBeenCalledTimes(1);
    } finally { c.dispose(); }
  });
  it("allows another game's request without erasing the first game's unknown outcome", async () => {
    const { controller: c, adapter: a } = await setup();
    a.save.mockRejectedValue(new DirectorError("unknown", "uncertain"));
    try {
      await c.save(); const first = c.snapshot().publicationBarrier;
      await c.load("other");
      c.add({ op: "add_marker", event_seq: 4, label: "other" });
      expect(canPublish(c.snapshot())).toBe(true);
      await c.save(); const second = c.snapshot().publicationBarrier;
      expect(second?.game).toBe("other");
      expect(second?.id).not.toBe(first?.id);
      await c.load(game);
      expect(c.snapshot().publicationBarrier).toEqual(first);
      await c.save();
      expect(a.save).toHaveBeenCalledTimes(2);
    } finally { c.dispose(); }
  });
  it.each([409, 503])("does not permanently lock a proven unpublished %s", async (status) => {
    const { controller: c, adapter: a } = await setup();
    a.save.mockRejectedValue(new DirectorError(String(status), "unpublished"));
    try {
      await c.save();
      expect(c.snapshot().publicationBarrier).toBeNull();
      expect(canPublish(c.snapshot())).toBe(true);
      await c.save();
      expect(a.save).toHaveBeenCalledTimes(2);
    } finally { c.dispose(); }
  });
  it("keeps events and all six original edits byte-stable through unknown recovery", async () => {
    const { controller: c, adapter: a } = await setup();
    const before = JSON.stringify(c.snapshot().events);
    a.save.mockRejectedValue(new Error("unknown"));
    try {
      await c.save(); await c.load("other"); await c.load(game);
      a.current = sample.combined; await c.reload(); c.restoreRecovery();
      expect(c.snapshot().draft?.edits).toEqual(sample.document.edits);
      expect(JSON.stringify(c.snapshot().events)).toBe(before);
      expect(createHash("sha256").update(sample.jsonl).digest("hex")).toBe(sample.hash);
      const original = c.snapshot().publicationBarrier?.document as OverrideFile;
      expect(Object.isFrozen(original.edits)).toBe(true);
    } finally { c.dispose(); }
  });
});
