import { describe, expect, it, vi } from "vitest";
import type { Timeline } from "../../src/shared/types";
import { DirectorController } from "../../src/director/session/controller";
import { DirectorError } from "../../src/director/editor/contracts";
import { deferred, sample, TestAdapter, TestClock } from "./test-support";

async function loaded() {
  const adapter = new TestAdapter();
  const clock = new TestClock();
  const sink = { publish: vi.fn(), clear: vi.fn() };
  const controller = new DirectorController(clock, sink);
  await controller.connect(adapter);
  await controller.load(sample.timeline.game_id);
  return { adapter, clock, controller, sink };
}
describe("director authority and frozen replay", () => {
  it("loads the complete real BotDriver game and seeks to independent final facts", async () => {
    const { controller, adapter } = await loaded();
    controller.seek(1e9);
    expect(controller.snapshot().preview?.overlay.status).toBe("FINISHED");
    const result = sample.events.at(-1);
    if (result?.type !== "GameFinished")
      throw new Error("Real terminal missing");
    expect(controller.snapshot().preview?.overlay.scores).toEqual(
      result.payload.scores,
    );
    expect(
      controller
        .snapshot()
        .preview?.characters.some((character) => character.anim === "win"),
    ).toBe(true);
    expect(controller.snapshot().playing).toBe(false);
    expect(adapter.sent.at(-1)).toMatchObject({
      type: "playhead",
      playing: false,
      t_ms: sample.timeline.duration_ms,
      rate: 1,
    });
    controller.seek(-100);
    expect(controller.snapshot().time).toBe(0);
    expect(() => controller.seek(NaN)).toThrow();
    controller.dispose();
  });
  it.each([0.5, 1, 1.5, 2, 4, 8])(
    "advances %sx from injected monotonic time, pauses without drift",
    async (rate) => {
      const { controller, clock, adapter } = await loaded();
      controller.seek(300);
      controller.speed(rate);
      controller.play();
      clock.advance(200);
      expect(controller.snapshot().time).toBe(300 + 200 * rate);
      expect(adapter.sent.at(-1)).toMatchObject({
        playing: true,
        rate,
        t_ms: 300 + 200 * rate,
        sent_at: 1764288000300,
      });
      controller.play();
      const time = controller.snapshot().time;
      clock.advance(10000);
      expect(controller.snapshot().time).toBe(time);
      expect(clock.callbacks.size).toBe(0);
      controller.dispose();
    },
  );
  it("reanchors rate, arbitrary reverse seek and end while playing", async () => {
    const { controller, clock } = await loaded();
    controller.play();
    clock.advance(100);
    controller.speed(8);
    clock.advance(100);
    expect(controller.snapshot().time).toBe(900);
    controller.seek(500);
    clock.advance(50);
    expect(controller.snapshot().time).toBe(900);
    clock.advance(sample.timeline.duration_ms);
    expect(controller.snapshot().time).toBe(sample.timeline.duration_ms);
    expect(controller.snapshot().playing).toBe(false);
    expect(clock.callbacks.size).toBe(0);
    expect(() => controller.speed(0)).toThrow();
    expect(() => controller.speed(Infinity)).toThrow();
    controller.dispose();
  });
  it("jumps via compiled event boundaries and synchronizes camera override/clear", async () => {
    const { controller, adapter } = await loaded();
    const edit = sample.document.edits[0]!;
    const boundary = Math.min(
      ...sample.timeline.clips
        .filter((clip) => clip.event_seq === edit.event_seq)
        .map((clip) => clip.start_ms),
    );
    controller.jump(edit.event_seq);
    expect(controller.snapshot().time).toBe(boundary);
    controller.camera("closeup_2");
    expect(adapter.sent.at(-1)).toEqual({
      type: "camera_override",
      camera: "closeup_2",
    });
    controller.camera(null);
    expect(adapter.sent.at(-1)).toEqual({
      type: "camera_override",
      camera: null,
    });
    controller.dispose();
  });
  it("saves all six edits, reuses published rev and retains event bytes", async () => {
    const { controller, adapter, sink } = await loaded();
    const original = JSON.stringify(controller.snapshot().events);
    sample.document.edits.forEach((edit) => controller.add(edit));
    expect(controller.snapshot().draft).toEqual(sample.document);
    await controller.save();
    expect(adapter.save.mock.calls[0]?.[1]).toEqual(sample.document);
    expect(controller.snapshot()).toMatchObject({
      dirty: false,
      saving: false,
      notice: "已保存并重新载入 · rev 2",
    });
    expect(controller.snapshot().draft?.base_rev).toBe(2);
    expect(controller.snapshot().savedFile).toEqual(sample.document);
    expect(controller.snapshot().timeline).toEqual(sample.combined);
    expect(sink.publish).toHaveBeenLastCalledWith(sample.combined);
    expect(JSON.stringify(controller.snapshot().events)).toBe(original);
    expect(Object.isFrozen(controller.snapshot().events[0]?.payload)).toBe(
      true,
    );
    await controller.reload();
    expect(controller.snapshot().draft?.edits).toHaveLength(6);
    controller.importFile(JSON.stringify(sample.document));
    expect(controller.snapshot().draft?.base_rev).toBe(2);
    controller.dispose();
  });
  it("recomputes seek bounds when publication shortens or extends timeline", async () => {
    const { controller, adapter } = await loaded();
    controller.seek(sample.timeline.duration_ms);
    sample.document.edits.forEach((edit) => controller.add(edit));
    await controller.save();
    expect(controller.snapshot().time).toBe(sample.timeline.duration_ms);
    controller.seek(sample.combined.duration_ms);
    adapter.current = { ...sample.timeline, rev: 3 };
    await controller.reload();
    expect(controller.snapshot().time).toBe(sample.timeline.duration_ms);
    expect(controller.snapshot().editable).toBe(false);
    controller.dispose();
  });
  it.each([
    "版本冲突：请重新载入并核对覆盖文件",
    "服务暂不可用，尚未确认保存",
    "发布结果不确定：停止重试，请由本机管理员核查",
  ])("does not report success for %s", async (code) => {
    const { controller, adapter } = await loaded();
    controller.add(sample.document.edits[0]!);
    adapter.save.mockRejectedValue(new DirectorError(code));
    await controller.save();
    expect(controller.snapshot().notice).toBe("");
    expect(controller.snapshot().error).toBe(code);
    expect(controller.snapshot().timeline?.rev).toBe(1);
    expect(controller.snapshot().dirty).toBe(true);
    controller.dispose();
  });
  it("fails closed after PUT success but unreadable/newer/old GET result", async () => {
    const { controller, adapter } = await loaded();
    sample.document.edits.forEach((edit) => controller.add(edit));
    adapter.timeline.mockRejectedValueOnce(new Error("sk-sensitive URL"));
    await controller.save();
    expect(controller.snapshot().notice).toContain("勿直接重试");
    expect(controller.snapshot().editable).toBe(false);
    expect(controller.snapshot().error).not.toContain("sensitive");
    expect(controller.snapshot().savedFile).toEqual(sample.document);
    await controller.reload();
    expect(controller.snapshot().draft).toEqual({
      ...sample.document,
      base_rev: 2,
    });
    expect(controller.snapshot().editable).toBe(true);
    controller.dispose();
  });
  it("fences a future reply for a previous game, including save completion", async () => {
    const { controller, adapter } = await loaded();
    const pending = deferred<Timeline>();
    adapter.timeline.mockReturnValueOnce(pending.promise);
    const first = controller.load(sample.timeline.game_id);
    const secondGame = "second";
    adapter.events.mockImplementation(async () =>
      sample.events.map((event) => ({ ...event, game_id: secondGame })),
    );
    adapter.current = { ...sample.timeline, game_id: secondGame };
    await controller.load(secondGame);
    pending.resolve(sample.combined);
    await first;
    expect(controller.snapshot().game).toBe(secondGame);
    expect(controller.snapshot().timeline?.rev).toBe(1);
    controller.dispose();
  });
  it("fences concurrent refresh and rejects old revision without replacing current", async () => {
    const { controller, adapter } = await loaded();
    const pending = deferred<Timeline>();
    adapter.timeline.mockReturnValueOnce(pending.promise);
    const old = controller.reload();
    adapter.current = sample.combined;
    await controller.reload();
    pending.resolve(sample.timeline);
    await old;
    expect(controller.snapshot().timeline?.rev).toBe(2);
    adapter.current = sample.timeline;
    await controller.reload();
    expect(controller.snapshot().timeline?.rev).toBe(2);
    expect(controller.snapshot().error).toContain("旧版本");
    controller.dispose();
  });
  it("does not overwrite latest selection with a delayed PUT completion", async () => {
    const { controller, adapter } = await loaded();
    const pending = deferred<number>();
    controller.add(sample.document.edits[0]!);
    adapter.save.mockReturnValueOnce(pending.promise);
    const saving = controller.save();
    await controller.selectTrack("other");
    pending.resolve(2);
    await saving;
    expect(controller.snapshot()).toMatchObject({
      game: "",
      saving: false,
      timeline: null,
      notice: "",
    });
    controller.dispose();
  });
  it("validates editor targets/imports and protects unknown existing full overrides", async () => {
    const { controller, adapter } = await loaded();
    controller.add({ op: "set_think_ms", event_seq: 0, duration_ms: 2 });
    expect(controller.snapshot().error).toContain("回合开始");
    controller.importFile('{"base_rev":100,"edits":[]}');
    expect(controller.snapshot().error).toContain("版本");
    controller.importFile('{"base_rev":1,"edits":[],"token":"secret"}');
    expect(controller.snapshot().error).toContain("格式");
    adapter.current = sample.combined;
    await controller.load(sample.timeline.game_id);
    expect(controller.snapshot().editable).toBe(false);
    controller.replaceEmpty();
    expect(controller.snapshot().draft).toEqual({ base_rev: 2, edits: [] });
    controller.dispose();
  });
  it("aborts all requests and cancels resources on unload/reconnect", async () => {
    const { controller, adapter, clock, sink } = await loaded();
    controller.play();
    const signal = adapter.timeline.mock.calls[0]?.[1];
    controller.dispose();
    expect(signal?.aborted).toBe(true);
    expect(adapter.closed).toBe(true);
    expect(clock.callbacks.size).toBe(0);
    expect(adapter.sent.at(-1)).toMatchObject({
      type: "playhead",
      playing: false,
    });
    expect(sink.clear).toHaveBeenCalled();
    adapter.handlers?.status("connected");
    expect(controller.snapshot().connection).toBe("disconnected");
  });
  it("pauses the old game before selection changes and refuses known older rev on reselect", async () => {
    const { controller, adapter, clock } = await loaded();
    controller.play();
    clock.advance(100);
    await controller.selectTrack("other");
    expect(adapter.sent.at(-2)).toMatchObject({
      type: "playhead",
      playing: false,
      t_ms: 100,
    });
    adapter.current = sample.combined;
    await controller.load(sample.timeline.game_id);
    adapter.current = sample.timeline;
    await controller.load(sample.timeline.game_id);
    expect(controller.snapshot().timeline).toBeNull();
    expect(controller.snapshot().error).toContain("旧版本");
    controller.dispose();
  });
  it("receives only current contiguous immutable events, including while saving", async () => {
    const { controller, adapter } = await loaded();
    const last = sample.events.at(-1)!;
    const before = controller.snapshot().events.length;
    adapter.handlers?.event({ ...last, game_id: "other", seq: before });
    adapter.handlers?.event(last);
    expect(controller.snapshot().events).toHaveLength(before);
    const pending = deferred<number>();
    adapter.save.mockReturnValueOnce(pending.promise);
    controller.add(sample.document.edits[0]!);
    const saving = controller.save();
    adapter.handlers?.event({ ...last, seq: before });
    expect(controller.snapshot().events).toHaveLength(before + 1);
    adapter.handlers?.event({ ...last, seq: before + 2 });
    expect(controller.snapshot().error).toContain("不连续");
    pending.reject(new Error("network"));
    await saving;
    controller.dispose();
  });
});
