/** Real public-compiled contents; higher revs are controlled publication envelopes. */
import type { OverrideFile, Timeline } from "../../src/shared/types";
import { decodeTimeline } from "../../src/director/editor/contracts";
import { DirectorController } from "../../src/director/session/controller";
import { deferred, sample, TestAdapter, TestClock } from "./test-support";
import other from "./fixtures/candidate-other-game.json";
import { decodeEvents } from "../../src/director/editor/contracts";

export const otherGame = other.timeline.game_id;

export const candidate: OverrideFile = {
  base_rev: 2,
  edits: [...sample.document.edits, {
    op: "add_marker", event_seq: 4, label: "seven-edit candidate, not published",
  }],
};
export function envelope(rev: number, game = sample.timeline.game_id): Timeline {
  // Public apply supports base1 only. Only top-level publication metadata is mapped.
  const source = game === sample.timeline.game_id ? sample.combined : other.timeline;
  return decodeTimeline({ ...source, rev });
}
export async function candidateSetup(outcome: "uncertain" | "pending") {
  const adapter = new TestAdapter();
  const timelines = new Map([[sample.timeline.game_id, sample.timeline]]);
  adapter.timeline.mockImplementation(async (game) =>
    structuredClone(timelines.get(game) ?? decodeTimeline(other.timeline)),
  );
  adapter.events.mockImplementation(async (game) =>
    game === sample.timeline.game_id
      ? structuredClone(sample.events) : decodeEvents(other.events, otherGame),
  );
  const controller = new DirectorController(new TestClock());
  await controller.connect(adapter); await controller.load(sample.timeline.game_id);
  sample.document.edits.forEach((edit) => controller.add(edit));
  const put = deferred<number>();
  if (outcome === "pending") adapter.save.mockReturnValueOnce(put.promise);
  else adapter.save.mockRejectedValueOnce(new Error("response lost"));
  const saving = controller.save();
  if (outcome === "pending") await controller.load(sample.timeline.game_id);
  else await saving;
  timelines.set(sample.timeline.game_id, envelope(2));
  await controller.reload(); controller.importFile(JSON.stringify(candidate));
  return { controller, adapter, timelines, put, saving };
}
