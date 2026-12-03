/** Same publication can receive a longer fact prefix without selecting or seeking. */
import { act, render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Timeline } from "../../../src/shared/types";
import { StagePage } from "../../../src/pages/StagePage";
import { createTimelineBridge, type StageWindow } from "../../../src/table/overlay/bridge";
import { StageSync } from "../../../src/table/frame/sync";
import { TestClock, TestSocket, deferred, playhead, settled, timelineCopy } from "./test-support";

function facts() {
  const suspended = timelineCopy("suspended");
  const playing = structuredClone(suspended);
  playing.clips = [playing.clips[0],
    ...playing.clips.slice(1).filter((clip) => clip.event_seq < 5)];
  return { playing, suspended };
}

function message(timeline: Timeline) {
  return { type: "pkddz:stage:timeline", version: 1,
    game_id: timeline.game_id, timeline_rev: timeline.rev, timeline };
}

function reorder(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(reorder);
  if (value === null || typeof value !== "object") return value;
  return Object.fromEntries(Object.entries(value).reverse()
    .map(([key, item]) => [key, reorder(item)]));
}

function bridgeHost() {
  const listeners = new Set<(event: MessageEvent) => void>();
  const opener = { closed: false, postMessage: vi.fn() } as unknown as Window;
  const host: StageWindow = { opener, location: { origin: "http://localhost:5173" },
    addEventListener: (_type, listener) => { listeners.add(listener); },
    removeEventListener: (_type, listener) => { listeners.delete(listener); } };
  const bridge = createTimelineBridge(host);
  const event = (timeline: Timeline) => ({ source: opener, origin: host.location.origin,
    data: message(timeline) }) as MessageEvent;
  const deliver = (timeline: Timeline) => listeners.forEach((listener) => listener(event(timeline)));
  return { bridge, listeners, opener, deliver, event };
}

describe("bridge monotonic cache and instance subscriptions", () => {
  it("reads the exact latest immutable cache without requesting, and stops on disposal", () => {
    const { bridge, deliver, opener } = bridgeHost(); const { suspended } = facts();
    const identity = { game_id: suspended.game_id, timeline_rev: suspended.rev };
    const listener = vi.fn(); bridge.subscribe(listener);
    expect(bridge.latest(identity)).toBeUndefined(); deliver(suspended);
    const cached = bridge.latest(identity);
    expect(cached).toEqual(suspended); expect(Object.isFrozen(cached)).toBe(true);
    expect(bridge.latest({ ...identity, game_id: "other" })).toBeUndefined();
    expect(bridge.latest({ ...identity, timeline_rev: 2 })).toBeUndefined();
    expect(bridge.latest(identity)).toBe(cached); expect(listener).toHaveBeenCalledTimes(1);
    expect(opener.postMessage).toHaveBeenCalledTimes(1);
    bridge.dispose(); expect(bridge.latest(identity)).toBeUndefined();
  });
  it("rejects older prefixes, skips structural repeats and accepts changed content at the same water", async () => {
    const { playing, suspended } = facts();
    const { bridge, deliver, opener } = bridgeHost();
    const listener = vi.fn(); bridge.subscribe(listener);
    const identity = { game_id: playing.game_id, timeline_rev: playing.rev };
    deliver(playing); deliver(suspended); deliver(playing);
    deliver(reorder(suspended) as Timeline);
    expect(listener).toHaveBeenCalledTimes(2);
    const latest = await bridge.load(identity, new AbortController().signal);
    expect(latest).toEqual(suspended);
    expect(Object.isFrozen(latest)).toBe(true);
    expect(listener.mock.calls[1]).toEqual([identity, latest]);
    const changed = structuredClone(suspended); changed.seats[0].display_name = "new";
    deliver(changed); expect(listener).toHaveBeenCalledTimes(3);
    changed.seats[0].display_name = "mutated after delivery";
    expect((await bridge.load(identity, new AbortController().signal))
      .seats[0].display_name).toBe("new");
    expect(opener.postMessage).toHaveBeenCalledTimes(1); bridge.dispose();
  });
  it("compares array order and arbitrary nested fields, including own special keys", () => {
    const { bridge, deliver } = bridgeHost(); const listener = vi.fn();
    bridge.subscribe(listener); const { suspended } = facts();
    suspended.clips.push({ id: "nested", track: "sfx", event_seq: 5,
      start_ms: 0, duration_ms: 1,
      payload: JSON.parse('{"__proto__":{"items":[1,2]},"constructor":true}') });
    deliver(suspended); deliver(reorder(suspended) as Timeline);
    expect(listener).toHaveBeenCalledTimes(1);
    suspended.clips.at(-1)!.payload = JSON.parse(
      '{"__proto__":{"items":[2,1]},"constructor":true}');
    deliver(suspended); expect(listener).toHaveBeenCalledTimes(2); bridge.dispose();
  });
  it("isolates instances and makes unsubscribe/dispose terminal, even for captured callbacks", async () => {
    const first = bridgeHost(); const second = bridgeHost(); const { suspended } = facts();
    const listener = vi.fn(); const other = vi.fn(); const late = vi.fn();
    const unsubscribe = first.bridge.subscribe(listener); second.bridge.subscribe(other);
    const captured = [...first.listeners][0]!;
    first.deliver(suspended); expect(other).not.toHaveBeenCalled();
    unsubscribe(); unsubscribe(); first.deliver({ ...suspended, rev: 2 });
    expect(listener).toHaveBeenCalledTimes(1);
    first.bridge.subscribe(late); first.bridge.dispose(); first.bridge.dispose();
    first.bridge.subscribe(late); captured(first.event({ ...suspended, rev: 3 }));
    expect(late).not.toHaveBeenCalled(); expect(first.listeners.size).toBe(0);
    await expect(first.bridge.load({ game_id: suspended.game_id, timeline_rev: 1 },
      new AbortController().signal)).rejects.toMatchObject({ name: "AbortError" });
    second.deliver(suspended); expect(other).toHaveBeenCalledTimes(1); second.bridge.dispose();
  });
});

describe("StageSync refresh of the WS-selected pair", () => {
  it("catches up before first ready with one draw and no extra ready request", async () => {
    const { playing, suspended } = facts(); const { bridge, deliver, opener } = bridgeHost();
    const socket = new TestSocket(); const clock = new TestClock();
    const sync = new StageSync({ render: false, clock, loader: bridge.load,
      latest: bridge.latest, socket: () => socket });
    const states: ReturnType<typeof sync.getSnapshot>[] = [];
    sync.subscribe(() => states.push(sync.getSnapshot()));
    const unsubscribe = bridge.subscribe((_identity, timeline) => sync.refresh(timeline));
    sync.start(); socket.message(playhead({ game_id: playing.game_id,
      t_ms: 2500, playing: true }));
    await settled(); clock.monotonic += 100;
    const requests = vi.mocked(opener.postMessage).mock.calls.length;
    const reads = clock.now.mock.calls.length;
    deliver(playing); deliver(suspended);
    expect(sync.getSnapshot().status).toBe("loading"); await settled();
    expect(sync.getSnapshot().state?.overlay.status).toBe("SUSPENDED");
    expect(states.filter((state) => state.status === "ready")
      .every((state) => state.timeline?.clips.at(-1)?.event_seq === 5)).toBe(true);
    expect(states.filter((state) => state.state !== null)
      .map((state) => state.state?.overlay.status)).toEqual(["SUSPENDED"]);
    expect(clock.now).toHaveBeenCalledTimes(reads + 1);
    expect(opener.postMessage).toHaveBeenCalledTimes(requests);
    expect(clock.request).not.toHaveBeenCalled();
    unsubscribe(); sync.dispose(); bridge.dispose();
  });
  it.each(["uncached", "invalid", "game", "rev", "older", "equal"])(
    "rejects unsafe or redundant latest callback output: %s", async (probe) => {
      const { playing, suspended } = facts(); const socket = new TestSocket();
      let cached: Timeline | undefined = suspended;
      if (probe === "uncached") cached = undefined;
      if (probe === "invalid") cached = { ...suspended, clips: [] } as unknown as Timeline;
      if (probe === "game") cached = { ...suspended, game_id: "other" };
      if (probe === "rev") cached = { ...suspended, rev: 2 };
      if (probe === "older") cached = playing;
      const latest = vi.fn(() => cached);
      const sync = new StageSync({ render: true, loader: async () => suspended,
        latest, socket: () => socket });
      sync.start(); socket.message(playhead({ game_id: suspended.game_id, t_ms: 2600 }));
      await settled(); expect(sync.getSnapshot().timeline).toEqual(suspended);
      expect(sync.getSnapshot().status).toBe("ready");
      expect(latest).toHaveBeenCalledExactlyOnceWith({ game_id: suspended.game_id,
        timeline_rev: suspended.rev }); sync.dispose();
    },
  );
  it.each(["invalid", "game", "rev"])(
    "checks loader output before consulting latest: %s", async (probe) => {
      const { suspended } = facts(); const socket = new TestSocket();
      let loaded = { ...suspended };
      if (probe === "invalid") loaded = { ...suspended, clips: [] } as unknown as Timeline;
      if (probe === "game") loaded = { ...suspended, game_id: "other" };
      if (probe === "rev") loaded = { ...suspended, rev: 2 };
      const latest = vi.fn(() => suspended);
      const sync = new StageSync({ render: true, loader: async () => loaded,
        latest, socket: () => socket });
      sync.start(); socket.message(playhead({ game_id: suspended.game_id }));
      await settled(); expect(sync.getSnapshot().status).toBe("load-error");
      expect(latest).not.toHaveBeenCalled(); sync.dispose();
    },
  );
  it.each(["dispose", "generation"])(
    "does not consult latest after pending selection cancellation: %s", async (probe) => {
      const { playing, suspended } = facts(); const socket = new TestSocket();
      const pending = deferred<Timeline>(); const next = deferred<Timeline>();
      const latest = vi.fn(() => suspended);
      const loader = vi.fn().mockReturnValueOnce(pending.promise)
        .mockReturnValueOnce(next.promise);
      const sync = new StageSync({ render: true, loader,
        latest, socket: () => socket });
      sync.start(); socket.message(playhead({ game_id: playing.game_id })); await settled();
      if (probe === "dispose") sync.dispose();
      if (probe === "generation") {
        socket.message({ type: "load", game_id: "another", timeline_rev: 2 });
      }
      pending.resolve(playing); await settled(); expect(latest).not.toHaveBeenCalled();
      expect(sync.getSnapshot().state).toBeNull(); sync.dispose();
    },
  );
  it.each([false, true])("draws current time without loading, ready, clock reset or playing change (%s)", async (playing) => {
    const factsNow = facts(); const socket = new TestSocket(); const clock = new TestClock();
    const onOpen = vi.fn(); const draw = vi.fn();
    const sync = new StageSync({ render: false, clock, socket: () => socket,
      loader: async () => factsNow.playing, onOpen });
    sync.start(); socket.dispatchEvent(new Event("open"));
    let time = 2600;
    if (playing) time = 2500;
    socket.message(playhead({ game_id: factsNow.playing.game_id, t_ms: time, playing }));
    await settled(); socket.message({ type: "camera_override", camera: "top" });
    // Advance the monotonic clock without running rAF: refresh must sample it now.
    clock.monotonic += 100; clock.wall += 100;
    const before = sync.getSnapshot(); const scheduled = [...clock.frames.keys()];
    const unsubscribe = sync.subscribe(draw); sync.refresh(factsNow.suspended);
    const after = sync.getSnapshot();
    expect(after.state?.overlay.status).toBe("SUSPENDED");
    expect(after.state?.timeMs).toBe(2600); expect(after.status).toBe("ready");
    expect(after.playing).toBe(playing); expect(after.identity).toBe(before.identity);
    expect(after.cameraOverride).toBe("top"); expect(draw).toHaveBeenCalledTimes(1);
    expect([...clock.frames.keys()]).toEqual(scheduled); expect(onOpen).toHaveBeenCalledTimes(1);
    const reads = clock.now.mock.calls.length;
    sync.refresh(reorder(factsNow.suspended) as Timeline); sync.refresh(factsNow.playing);
    expect(sync.getSnapshot()).toBe(after); expect(draw).toHaveBeenCalledTimes(1);
    expect(clock.now).toHaveBeenCalledTimes(reads);
    factsNow.suspended.seats[0].display_name = "same-water update";
    sync.refresh(factsNow.suspended); expect(draw).toHaveBeenCalledTimes(2);
    factsNow.suspended.seats[0].display_name = "mutation";
    expect(sync.getSnapshot().timeline?.seats[0].display_name).toBe("same-water update");
    expect(Object.isFrozen(sync.getSnapshot().timeline?.clips)).toBe(true);
    unsubscribe(); sync.dispose();
  });
  it("cannot select before WS, during loading, across games/revs, or after disconnect/dispose", async () => {
    const { playing, suspended } = facts(); const pending = deferred<Timeline>();
    const socket = new TestSocket(); const loader = vi.fn(() => pending.promise);
    const sync = new StageSync({ render: true, loader, socket: () => socket });
    sync.start(); const waiting = sync.getSnapshot(); sync.refresh(suspended);
    expect(sync.getSnapshot()).toBe(waiting); expect(loader).not.toHaveBeenCalled();
    socket.message(playhead({ game_id: playing.game_id, t_ms: 2600 })); await settled();
    const loading = sync.getSnapshot(); sync.refresh(suspended);
    expect(sync.getSnapshot()).toBe(loading);
    pending.resolve(playing); await settled(); const ready = sync.getSnapshot();
    sync.refresh({ ...suspended, game_id: "another" }); sync.refresh({ ...suspended, rev: 2 });
    sync.refresh({ ...suspended, rev: 0 });
    sync.refresh({ ...suspended, clips: [] } as unknown as Timeline);
    expect(sync.getSnapshot()).toBe(ready); expect(loader).toHaveBeenCalledTimes(1);
    socket.dispatchEvent(new Event("close")); const disconnected = sync.getSnapshot();
    sync.refresh(suspended); expect(sync.getSnapshot()).toBe(disconnected);
    sync.dispose(); sync.refresh(suspended); expect(sync.getSnapshot()).toBe(disconnected);
    expect(socket.send).not.toHaveBeenCalled();
  });
  it("cannot refresh a load error or a disposed ready instance", async () => {
    const { playing, suspended } = facts(); const socket = new TestSocket();
    const loader = vi.fn().mockRejectedValueOnce(new Error("load failed"))
      .mockResolvedValueOnce(playing);
    const sync = new StageSync({ render: true, loader, socket: () => socket });
    sync.start(); socket.message(playhead({ game_id: playing.game_id })); await settled();
    const error = sync.getSnapshot(); expect(error.status).toBe("load-error");
    sync.refresh(suspended); expect(sync.getSnapshot()).toBe(error);
    socket.message({ type: "load", game_id: playing.game_id, timeline_rev: playing.rev });
    await settled(); expect(sync.getSnapshot().status).toBe("ready"); sync.dispose();
    const disposed = sync.getSnapshot(); sync.refresh(suspended);
    expect(sync.getSnapshot()).toBe(disposed);
  });
});

afterEach(() => { vi.unstubAllGlobals(); });

describe("StagePage default bridge subscription wiring", () => {
  it.each(["A-B", "B-A", "custom"])(
    "settles a same-turn pending delivery directly without old ready or extra requests: %s",
    async (order) => {
      const { playing, suspended } = facts(); const socket = new TestSocket();
      const opener = { closed: false, postMessage: vi.fn() }; vi.stubGlobal("opener", opener);
      const pending = deferred<Timeline>(); let props = {};
      if (order === "custom") props = { loader: () => pending.promise };
      const view = render(<StagePage search="?render=1" socket={() => socket} {...props} />);
      const deliver = (timeline: Timeline) => window.dispatchEvent(new MessageEvent("message", {
        origin: window.location.origin, source: opener as unknown as Window, data: message(timeline),
      }));
      await act(async () => {
        socket.message(playhead({ game_id: playing.game_id, t_ms: 2600 })); await settled();
      });
      expect(view.container.querySelector("main")?.getAttribute("data-sync")).toBe("loading");
      const requests = opener.postMessage.mock.calls.length;
      await act(async () => {
        if (order === "B-A") { deliver(suspended); deliver(playing); }
        else { deliver(playing); deliver(suspended); }
        pending.resolve(playing); await settled();
      });
      expect(view.container.querySelector("main")?.getAttribute("data-sync")).toBe("ready");
      if (order === "custom") expect(view.container.textContent).toContain("对局进行中");
      else expect(view.container.textContent).toContain("对局已挂起");
      expect(opener.postMessage).toHaveBeenCalledTimes(requests); view.unmount();
    },
  );
  it.each([false, true])("refreshes only the default loader and releases on unmount (custom=%s)", async (custom) => {
    const { playing, suspended } = facts(); const socket = new TestSocket();
    const opener = { closed: false, postMessage: vi.fn() }; vi.stubGlobal("opener", opener);
    const loader = vi.fn(async () => playing); const clock = new TestClock();
    let props = {};
    if (custom) props = { loader };
    const view = render(<StagePage search="?render=1" socket={() => socket} clock={clock} {...props} />);
    const deliver = (timeline: Timeline) => window.dispatchEvent(new MessageEvent("message", {
      origin: window.location.origin, source: opener as unknown as Window, data: message(timeline),
    }));
    await act(async () => {
      deliver(playing); socket.message(playhead({ game_id: playing.game_id, t_ms: 2600 }));
      await settled();
    });
    expect(view.container.textContent).toContain("对局进行中");
    const readyCount = opener.postMessage.mock.calls.length;
    act(() => { deliver({ ...suspended, game_id: "other" }); deliver({ ...suspended, rev: 2 }); });
    expect(view.container.textContent).toContain("对局进行中");
    act(() => { deliver(suspended); deliver(reorder(suspended) as Timeline); deliver(playing); });
    if (custom) expect(view.container.textContent).toContain("对局进行中");
    else expect(view.container.textContent).toContain("对局已挂起");
    expect(view.container.querySelector("main")?.getAttribute("data-sync")).toBe("ready");
    expect(opener.postMessage).toHaveBeenCalledTimes(readyCount);
    const remove = vi.spyOn(window, "removeEventListener"); view.unmount();
    expect(remove).toHaveBeenCalledWith("message", expect.any(Function));
    deliver(suspended); expect(socket.close).toHaveBeenCalledTimes(1); remove.mockRestore();
  });
});
