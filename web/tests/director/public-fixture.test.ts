// @vitest-environment node
import { createHash } from "node:crypto";
import { describe, expect, it } from "vitest";
import { decodeTimeline } from "../../src/director/editor/contracts";
import { DirectorController } from "../../src/director/session/controller";
import { sample, TestAdapter, TestClock } from "./test-support";

describe("public BotDriver/T25 corpus", () => {
  it("pins actual immutable event bytes and hand-count/score facts", () => {
    expect(sample.events).toHaveLength(174);
    expect(createHash("sha256").update(sample.jsonl).digest("hex")).toBe(
      "7859a5a740fe0650de22ee5668ed8664bd0b61f6859ef76b1df4865a9e12a0f3",
    );
    expect(sample.hash).toBe(
      "7859a5a740fe0650de22ee5668ed8664bd0b61f6859ef76b1df4865a9e12a0f3",
    );
    expect(sample.timeline.duration_ms).toBe(106100);
    expect(sample.combined.duration_ms).toBe(109300);
    const final = sample.combined.clips
      .filter((clip) => clip.track === "overlay")
      .at(-1)!;
    expect(final.payload).toMatchObject({
      status: "FINISHED",
      hands: { "0": "7799JJ", "1": "88TT", "2": "" },
      cards_left: { "0": 6, "1": 4, "2": 0 },
      scores: [-2, 1, 1],
      last_move: { seat: 2, move: { text: "2" } },
    });
  });
  it.each([
    ["set_camera", 106100],
    ["set_taunt", 106100],
    ["set_think_ms", 106800],
    ["slowmo", 107100],
    ["insert_pause", 107600],
    ["add_marker", 106100],
  ] as const)(
    "saves and reloads independently compiled %s output",
    async (op, duration) => {
      const adapter = new TestAdapter();
      const current = decodeTimeline(sample.singles[op]);
      adapter.save.mockImplementation(async () => {
        adapter.current = current;
        return 2;
      });
      const controller = new DirectorController(new TestClock());
      await controller.connect(adapter);
      await controller.load(sample.timeline.game_id);
      const before = createHash("sha256")
        .update(JSON.stringify(controller.snapshot().events))
        .digest("hex");
      const edit = sample.document.edits.find((edit) => edit.op === op)!;
      controller.add(edit);
      await controller.save();
      expect(adapter.save.mock.calls[0]?.[1]).toEqual({
        base_rev: 1,
        edits: [edit],
      });
      expect(controller.snapshot().timeline?.duration_ms).toBe(duration);
      controller.seek(duration);
      expect(controller.snapshot().preview?.overlay.scores).toEqual([-2, 1, 1]);
      expect(
        createHash("sha256")
          .update(JSON.stringify(controller.snapshot().events))
          .digest("hex"),
      ).toBe(before);
      controller.dispose();
    },
  );
});
