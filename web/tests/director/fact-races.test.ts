import { waitFor } from "@testing-library/react";
import { createHash } from "node:crypto";
import { describe, expect, it, vi } from "vitest";
import type { Timeline } from "../../src/shared/types";
import { DirectorController } from "../../src/director/session/controller";
import { decodeTimeline } from "../../src/director/editor/contracts";
import { deferred, sample, TestAdapter, TestClock } from "./test-support";
import prefixes from "./fixtures/public-prefixes.json";
import more from "./fixtures/public-prefixes-more.json";

async function partial() {
  const adapter = new TestAdapter();
  adapter.current = decodeTimeline(more["3"].base);
  adapter.events.mockResolvedValue(structuredClone(sample.events.slice(0, 3)));
  const sink = { publish: vi.fn() };
  const controller = new DirectorController(new TestClock(), sink);
  await controller.connect(adapter);
  return { adapter, controller, sink };
}
describe("F2 HTTP prefix / WS suffix", () => {
  it("retains real ToolCalled3/ActionPlayed4, follows with TurnStarted5 and never changes raw event bytes", async () => {
    const { adapter, controller } = await partial();
    const get = deferred<Timeline>();
    adapter.timeline.mockReturnValueOnce(get.promise);
    const loading = controller.load(sample.timeline.game_id);
    adapter.handlers?.event(sample.events[3]!);
    adapter.handlers?.event(sample.events[4]!);
    get.resolve(decodeTimeline(prefixes["5"]));
    await loading;
    expect(controller.snapshot().events.map((event) => event.seq)).toEqual([
      0, 1, 2, 3, 4,
    ]);
    expect(controller.snapshot().error).toBe("");
    adapter.current = decodeTimeline(more["6"].base);
    adapter.handlers?.event(sample.events[5]!);
    await waitFor(() =>
      expect(controller.snapshot().timeline).toEqual(adapter.current),
    );
    controller.seek(adapter.current.duration_ms);
    expect(controller.snapshot().preview?.overlay).toMatchObject({
      turn_id: 2,
      seat: 1,
      cards_left: { "0": 19 },
    });
    const hash = (value: unknown) =>
      createHash("sha256").update(JSON.stringify(value)).digest("hex");
    expect(hash(controller.snapshot().events)).toBe(
      hash(sample.events.slice(0, 6)),
    );
    expect(Object.isFrozen(controller.snapshot().events[4]?.payload)).toBe(
      true,
    );
    controller.dispose();
  });
  it("retains WS 0/1 when delayed HTTP supplies only 0", async () => {
    const { adapter, controller } = await partial();
    const events = deferred<typeof sample.events>();
    adapter.events.mockReturnValueOnce(events.promise);
    adapter.current = decodeTimeline(prefixes["2"]);
    const loading = controller.load(sample.timeline.game_id);
    adapter.handlers?.event(sample.events[0]!);
    adapter.handlers?.event(sample.events[1]!);
    events.resolve([sample.events[0]!]);
    await loading;
    expect(controller.snapshot().events.map((event) => event.seq)).toEqual([
      0, 1,
    ]);
    controller.dispose();
  });
  it.each(["gap", "conflict"])(
    "keeps %s diagnostics through timeline refresh and editing",
    async (kind) => {
      const { adapter, controller } = await partial();
      const get = deferred<Timeline>();
      adapter.timeline.mockReturnValueOnce(get.promise);
      const loading = controller.load(sample.timeline.game_id);
      if (kind === "gap") adapter.handlers?.event(sample.events[4]!);
      else
        adapter.handlers?.event({
          ...sample.events[0]!,
          ts: "2026-11-28T00:00:01Z",
        });
      get.resolve(decodeTimeline(prefixes["5"]));
      await loading;
      expect(controller.snapshot().error).toContain(
        kind === "gap" ? "不连续" : "矛盾",
      );
      adapter.current = decodeTimeline(prefixes["5"]);
      await controller.reload();
      controller.add({ op: "set_think_ms", event_seq: 2, duration_ms: 1500 });
      expect(controller.snapshot().error).toContain(
        kind === "gap" ? "不连续" : "矛盾",
      );
      expect(controller.snapshot().events.at(-1)?.seq ?? -1).toBeLessThan(4);
      controller.dispose();
    },
  );
});

describe("F3 bounded fact-generation refresh after PUT", () => {
  it.each(["selection", "disconnect"])(
    "fences a queued save follow-up after %s",
    async (action) => {
      const { adapter, controller, sink } = await partial();
      await controller.load(sample.timeline.game_id);
      controller.add({ op: "set_think_ms", event_seq: 2, duration_ms: 1500 });
      adapter.save.mockResolvedValue(2);
      const verify = deferred<Timeline>(),
        follow = deferred<Timeline>();
      adapter.timeline
        .mockReturnValueOnce(verify.promise)
        .mockReturnValueOnce(follow.promise);
      const saving = controller.save();
      await Promise.resolve();
      await Promise.resolve();
      adapter.handlers?.event(sample.events[3]!);
      adapter.handlers?.event(sample.events[4]!);
      verify.resolve(decodeTimeline(more["3"].saved));
      await waitFor(() => expect(adapter.timeline).toHaveBeenCalledTimes(3));
      const signal = adapter.timeline.mock.calls[2]![1];
      if (action === "selection") await controller.selectTrack("other");
      else controller.disconnect();
      follow.resolve(decodeTimeline(more["5"].saved));
      await saving;
      expect(signal.aborted).toBe(true);
      expect(controller.snapshot()).toMatchObject({
        game: "",
        timeline: null,
        saving: false,
        publication: null,
      });
      expect(sink.publish).toHaveBeenCalledTimes(1);
      expect(adapter.save).toHaveBeenCalledTimes(1);
      controller.dispose();
    },
  );
  it("GETs again for real facts arriving during verification, and only publishes caught-up overlays", async () => {
    const { adapter, controller, sink } = await partial();
    await controller.load(sample.timeline.game_id);
    controller.add({ op: "set_think_ms", event_seq: 2, duration_ms: 1500 });
    adapter.save.mockImplementation(async () => {
      adapter.current = decodeTimeline(more["5"].saved);
      return 2;
    });
    const get = deferred<Timeline>();
    adapter.timeline.mockReturnValueOnce(get.promise);
    const saving = controller.save();
    await Promise.resolve();
    await Promise.resolve();
    adapter.handlers?.event(sample.events[3]!);
    adapter.handlers?.event(sample.events[4]!);
    get.resolve(decodeTimeline(prefixes.saved3));
    await saving;
    expect(adapter.timeline).toHaveBeenCalledTimes(3);
    expect(adapter.save).toHaveBeenCalledTimes(1);
    expect(sink.publish).toHaveBeenCalledTimes(2);
    expect(sink.publish).toHaveBeenLastCalledWith(
      decodeTimeline(more["5"].saved),
    );
    controller.seek(controller.snapshot().timeline!.duration_ms);
    expect(controller.snapshot().preview?.overlay).toMatchObject({
      hands: { "0": "345577899TJJJQKKA2D" },
      cards_left: { "0": 19 },
      last_move: { move: { text: "3" } },
    });
    controller.dispose();
  });
  it("coalesces a burst during GET and fences queued work after new selection", async () => {
    const { adapter, controller, sink } = await partial();
    await controller.load(sample.timeline.game_id);
    const get = deferred<Timeline>();
    adapter.timeline.mockReturnValueOnce(get.promise);
    adapter.handlers?.event(sample.events[3]!);
    adapter.handlers?.event(sample.events[4]!);
    expect(adapter.timeline).toHaveBeenCalledTimes(2);
    await controller.selectTrack("other");
    get.resolve(decodeTimeline(more["3"].base));
    await Promise.resolve();
    await Promise.resolve();
    expect(controller.snapshot()).toMatchObject({
      game: "",
      timeline: null,
      busy: false,
    });
    expect(sink.publish).toHaveBeenCalledTimes(1);
    expect(adapter.timeline).toHaveBeenCalledTimes(2);
    controller.dispose();
  });
  it("bounds a stale backend to one follow-up, retains diagnosis and never repeats PUT", async () => {
    const { adapter, controller, sink } = await partial();
    await controller.load(sample.timeline.game_id);
    controller.add({ op: "set_think_ms", event_seq: 2, duration_ms: 1500 });
    adapter.save.mockResolvedValue(2);
    const get = deferred<Timeline>();
    adapter.timeline.mockReturnValueOnce(get.promise);
    adapter.current = decodeTimeline(more["3"].saved);
    const saving = controller.save();
    await Promise.resolve();
    await Promise.resolve();
    adapter.handlers?.event(sample.events[3]!);
    adapter.handlers?.event(sample.events[4]!);
    get.resolve(adapter.current);
    await saving;
    expect(adapter.timeline).toHaveBeenCalledTimes(3);
    expect(sink.publish).toHaveBeenCalledTimes(1);
    expect(controller.snapshot().error).toContain("尚未追上");
    expect(controller.snapshot().publication).not.toBeNull();
    await controller.save();
    expect(adapter.save).toHaveBeenCalledTimes(1);
    controller.dispose();
  });
});
