/** F1–F4 regressions use real React lifetimes, real folded facts and injected IO. */
import { StrictMode } from "react";
import { act, render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { OverlayPayload, Timeline } from "../../../src/shared/types";
import { StagePage } from "../../../src/pages/StagePage";
import { createTimelineBridge, type StageWindow } from "../../../src/table/overlay/bridge";
import { isStageTimeline } from "../../../src/table/overlay/contracts";
import { isFiniteJson } from "../../../src/table/frame/json-data";
import { StageSync } from "../../../src/table/frame/sync";
import { installRenderSeek } from "../../../src/table/frame/render-seek";
import { TestClock, TestSocket, playhead, sample, settled, timelineCopy } from "./test-support";

const noSocket = () => null;
afterEach(() => { delete window.__seek; });

function snapshot(name: string, change: (payload: OverlayPayload) => void): Timeline {
  const timeline = timelineCopy(name);
  const clip = timeline.clips.find((item) => item.track === "overlay");
  if (clip?.track !== "overlay") throw new Error("Missing overlay");
  change(clip.payload);
  return timeline;
}

function host() {
  const listeners = new Set<(event: MessageEvent) => void>();
  const opener = { closed: false, postMessage: vi.fn() } as unknown as Window;
  const windowHost: StageWindow = {
    opener, location: { origin: "http://localhost:5173" },
    addEventListener: (_type, listener) => { listeners.add(listener); },
    removeEventListener: (_type, listener) => { listeners.delete(listener); },
  };
  const bridge = createTimelineBridge(windowHost);
  return { bridge, deliver(timeline: unknown) {
    const value = timeline as Timeline;
    listeners.forEach((listener) => listener({ origin: windowHost.location.origin,
      source: opener, data: { type: "pkddz:stage:timeline", version: 1,
        game_id: value.game_id, timeline_rev: value.rev, timeline },
    } as MessageEvent));
  } };
}

describe("F3 Q017 local invariants before either loading boundary", () => {
  it.each([
    ["PLAYING", "base"], ["CREATED", "zero_created"],
    ["DEALT", "zero_dealt"], ["SUSPENDED", "suspended"],
  ])("%s cannot contain nonterminal formal scores", (_status, name) => {
    const timeline = timelineCopy(name);
    timeline.clips.forEach((clip) => {
      if (clip.track === "overlay" && !["FINISHED", "FORFEITED"].includes(clip.payload.status)) {
        clip.payload.scores = [2, -1, -1];
      }
    });
    expect(isStageTimeline(timeline)).toBe(false);
  });
  it.each([
    ["created hands", () => snapshot("base", (p) => {
      p.status = "CREATED"; p.turn_id = null; p.seat = null;
    })],
    ["created pending move", () => snapshot("zero_created", (p) => {
      p.last_move = { seat: 0, move: { kind: "single", main_rank: 0, length: 1, text: "3" } };
    })],
    ["dealt hand sizes", () => snapshot("zero_dealt", (p) => {
      p.hands["0"] = p.hands["0"].slice(1); p.cards_left["0"] -= 1;
    })],
    ["dealt active turn", () => snapshot("zero_dealt", (p) => { p.turn_id = 1; p.seat = 0; })],
    ["suspended no retained turn", () => snapshot("suspended", (p) => {
      p.status = "SUSPENDED"; p.turn_id = null; p.seat = null;
    })],
    ["finished missing winning move", () => snapshot("base", (p) => {
      p.status = "FINISHED"; p.turn_id = null; p.seat = null; p.scores = [2, -1, -1];
    })],
    ["forfeited arbitrary scores", () => snapshot("base", (p) => {
      p.status = "FORFEITED"; p.turn_id = null; p.seat = null; p.scores = [9, 8, 7];
    })],
    ["nonofficial landlord seat", () => snapshot("base", (p) => { p.landlord_seat = 1; })],
  ] as const)("rejects %s", (_label, value) => {
    expect(isStageTimeline(value())).toBe(false);
  });
  it("retains the real PLAYING empty winning hand before GameFinished, without inferring scores", () => {
    const fixture = sample("finished");
    const fact = Object.values(fixture.folds).find((p) =>
      p.status === "PLAYING" && p.cards_left["0"] === 0);
    expect(fact).toBeDefined();
    const timeline = timelineCopy("zero_created");
    timeline.clips[0].payload = structuredClone(fact!);
    expect(isStageTimeline(timeline)).toBe(true);
    expect(fact?.scores).toEqual([0, 0, 0]);
    expect(isStageTimeline(timelineCopy("finished"))).toBe(true);
    expect(isStageTimeline(timelineCopy("rocket_forfeit"))).toBe(true);
  });
  it("rejects the same malformed scores through trusted loader and opener cache", async () => {
    const timeline = snapshot("base", (p) => { p.scores = [2, -1, -1]; });
    const socket = new TestSocket(); const clock = new TestClock();
    const sync = new StageSync({ render: true, clock, socket: () => socket,
      loader: async () => timeline });
    sync.start(); socket.message(playhead({ game_id: timeline.game_id })); await settled();
    expect(sync.getSnapshot().status).toBe("load-error");
    expect(sync.getSnapshot().state).toBeNull(); sync.dispose();
    const { bridge, deliver } = host(); const abort = new AbortController();
    const resolved = vi.fn(); const promise = bridge.load({ game_id: timeline.game_id,
      timeline_rev: timeline.rev }, abort.signal).then(resolved, () => {});
    deliver(timeline); await settled(); expect(resolved).not.toHaveBeenCalled();
    deliver(timelineCopy()); await promise; expect(resolved).toHaveBeenCalledTimes(1);
    bridge.dispose();
  });
});

describe("F4 finite own JSON data, preserving legal special keys", () => {
  it.each([new Date(), new Map(), new Set(), new ArrayBuffer(1), new Uint8Array(1),
    /pattern/, new Number(1), Object.create({ field: 1 }), undefined, Infinity, NaN,
    1n, Symbol("value"), () => 1])("rejects non-JSON payload %s before copying", (value) => {
    const timeline = timelineCopy();
    timeline.clips.push({ id: "host-object", track: "sfx", event_seq: 0,
      start_ms: 0, duration_ms: 1, payload: { value } } as unknown as Timeline["clips"][number]);
    expect(isStageTimeline(timeline)).toBe(false);
  });
  it("rejects inherited required data, cycles, getters and toJSON without invoking them", () => {
    expect(isStageTimeline(Object.create(timelineCopy()))).toBe(false);
    const nested = timelineCopy(); nested.seats[0] = Object.create(nested.seats[0]);
    expect(isStageTimeline(nested)).toBe(false);
    const getter = vi.fn(() => 1); const toJSON = vi.fn(() => ({}));
    const accessor = Object.defineProperty({}, "value", { enumerable: true, get: getter });
    const cyclic: Record<string, unknown> = {}; cyclic.self = cyclic;
    [accessor, { toJSON }, cyclic, new Array(2)].forEach((value) => {
      expect(isFiniteJson(value)).toBe(false);
    });
    expect(getter).not.toHaveBeenCalled(); expect(toJSON).not.toHaveBeenCalled();
  });
  it("preserves own __proto__/constructor keys, null prototypes and repeated JSON references", async () => {
    const payload = JSON.parse('{"__proto__":{"safe":true},"constructor":{"value":[null,false,3,"字"]}}');
    const shared = { value: 1 }; const plain = Object.assign(Object.create(null), { a: shared, b: shared });
    expect(isFiniteJson(plain)).toBe(true);
    const timeline = timelineCopy();
    timeline.clips.push({ id: "safe-special-keys", track: "sfx", event_seq: 0,
      start_ms: 0, duration_ms: 1, payload });
    const { bridge, deliver } = host(); deliver(timeline);
    const copy = await bridge.load({ game_id: timeline.game_id, timeline_rev: timeline.rev },
      new AbortController().signal);
    expect(copy.clips.at(-1)?.payload).toEqual(payload);
    expect(Object.hasOwn(copy.clips.at(-1)!.payload, "__proto__")).toBe(true);
    expect(Object.hasOwn(copy.clips.at(-1)!.payload, "constructor")).toBe(true);
    expect(Object.getPrototypeOf(copy.clips.at(-1)!.payload)).toBe(Object.prototype);
    expect(Object.prototype).not.toHaveProperty("safe"); bridge.dispose();
  });
});

describe("F1 actual React render ownership without a module registry", () => {
  const orders = [[0, 1, 2], [0, 2, 1], [1, 0, 2], [1, 2, 0], [2, 0, 1], [2, 1, 0]];
  it.each(orders)("restores the original for unmount order %i/%i/%i", (...order) => {
    for (const hasOriginal of [false, true]) {
      const original = vi.fn(); if (hasOriginal) window.__seek = original;
      const views = Array.from({ length: 3 }, () => render(
        <StagePage search="?render=1" socket={noSocket} />));
      const last = window.__seek;
      order.forEach((index) => views[index]!.unmount());
      expect(window.__seek).toBe(hasOriginal ? original : undefined);
      expect(window.__seek).not.toBe(last); delete window.__seek;
    }
  });
  it("preserves later external overrides and StrictMode remounts", () => {
    const original = vi.fn(); const external = vi.fn(); window.__seek = original;
    const a = render(<StrictMode><StagePage search="?render=1" socket={noSocket} /></StrictMode>);
    const b = render(<StagePage search="?render=1" socket={noSocket} />);
    window.__seek = external; a.unmount();
    const c = render(<StrictMode><StagePage search="?render=1" socket={noSocket} /></StrictMode>);
    b.unmount(); c.unmount(); expect(window.__seek).toBe(external);
  });
  it("preserves an external deletion and keeps window ownership isolated", () => {
    const original = vi.fn(); const first = { __seek: original };
    const second: { __seek?: (time: number) => void } = {};
    const releaseA = installRenderSeek(first, vi.fn());
    const releaseB = installRenderSeek(second, vi.fn());
    delete second.__seek; releaseA(); releaseB();
    expect(first.__seek).toBe(original); expect(second.__seek).toBeUndefined();
  });
  it("keeps B seek updating B DOM after A is destroyed, then restores O", async () => {
    const original = vi.fn(); window.__seek = original;
    const timeline = timelineCopy(); const aWire = new TestSocket(); const bWire = new TestSocket();
    const clock = new TestClock(); const loader = async () => timeline;
    const a = render(<StagePage search="?render=1" socket={() => aWire} loader={loader} clock={clock} />);
    const b = render(<StagePage search="?render=1" socket={() => bWire} loader={loader} clock={clock} />);
    await act(async () => {
      [aWire, bWire].forEach((wire) => wire.message(playhead({ game_id: timeline.game_id })));
      await settled();
    });
    a.unmount(); act(() => window.__seek?.(1500));
    expect(b.container.querySelector("time")?.textContent).toContain("00:01.500");
    b.unmount(); expect(window.__seek).toBe(original);
    expect(clock.now).not.toHaveBeenCalled(); expect(clock.epoch).not.toHaveBeenCalled();
    expect(clock.request).not.toHaveBeenCalled();
  });
});

describe("F2 injected transport lifetime is terminal and idempotent", () => {
  it.each(["error", "close"])("invalidates all captured callbacks after %s", async (kind) => {
    const clock = new TestClock(); const socket = new TestSocket(); const onOpen = vi.fn();
    const sync = new StageSync({ render: false, clock, socket: () => socket,
      loader: async () => timelineCopy(), onOpen });
    sync.start(); socket.message(playhead({ game_id: timelineCopy().game_id,
      t_ms: 1000, playing: true })); await settled(); clock.advance(100);
    const callbacks = [...socket.listeners.values()].flatMap((set) => [...set]);
    socket.dispatchEvent(new Event(kind)); const frozen = sync.getSnapshot();
    const reads = clock.now.mock.calls.length;
    callbacks.forEach((callback) => callback(new MessageEvent("message", {
      data: JSON.stringify(playhead({ game_id: timelineCopy().game_id,
        playing: true, t_ms: 2000, sent_at: 10101 })),
    })));
    sync.start(); clock.advance(200);
    expect(sync.getSnapshot()).toBe(frozen); expect(clock.frames.size).toBe(0);
    expect(clock.now).toHaveBeenCalledTimes(reads); expect(onOpen).not.toHaveBeenCalled();
    expect([...socket.listeners.values()].every((set) => !set.size)).toBe(true);
    sync.dispose(); expect(socket.close).toHaveBeenCalledTimes(1);
  });
});
