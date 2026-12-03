/** Private bootstrap is fail-closed on source, origin, shape and Timeline identity. */
import { describe, expect, it, vi } from "vitest";
import { createTimelineBridge, type StageWindow } from "../../../src/table/overlay/bridge";
import { isStageTimeline } from "../../../src/table/overlay/contracts";
import { timelineCopy, settled } from "./test-support";

function setup(opener = true) {
  const listeners = new Set<(event: MessageEvent) => void>();
  const postMessage = vi.fn();
  const source = { postMessage, closed: false } as unknown as Window;
  const host: StageWindow = {
    location: { origin: "http://localhost:5173" }, opener: opener ? source : null,
    addEventListener: (_type, listener) => { listeners.add(listener); },
    removeEventListener: (_type, listener) => { listeners.delete(listener); },
  };
  const bridge = createTimelineBridge(host);
  const timeline = timelineCopy();
  const identity = { game_id: timeline.game_id, timeline_rev: timeline.rev };
  const data = { type: "pkddz:stage:timeline", version: 1, ...identity, timeline };
  function deliver(value: unknown = data, origin = host.location.origin, from: MessageEventSource = source) {
    const event = { data: value, origin, source: from } as MessageEvent;
    listeners.forEach((listener) => listener(event));
  }
  return { bridge, host, identity, timeline, data, deliver, postMessage, source, listeners };
}

describe("same-origin registered opener bootstrap", () => {
  it("sends exact initial and missing-version requests once, never a wildcard or token", async () => {
    const { bridge, identity, deliver, postMessage } = setup();
    expect(postMessage).toHaveBeenCalledWith({ type: "pkddz:stage:ready", version: 1,
      game_id: null, timeline_rev: null }, "http://localhost:5173");
    const abort = new AbortController();
    const first = bridge.load(identity, abort.signal); const second = bridge.load(identity, abort.signal);
    expect(postMessage).toHaveBeenCalledTimes(2);
    expect(postMessage.mock.calls[1]).toEqual([{ type: "pkddz:stage:ready", version: 1,
      ...identity }, "http://localhost:5173"]);
    deliver(); expect(await first).toEqual(await second);
    await bridge.load(identity, abort.signal); expect(postMessage).toHaveBeenCalledTimes(2);
    bridge.dispose();
  });
  it.each(["origin", "source", "extra", "version", "missing-version", "outer-game",
    "identity", "schema", "seats", "count", "turn"]) (
    "discards invalid %s deliveries without resolving a pending version", async (probe) => {
      const { bridge, data, timeline, identity, deliver, source } = setup();
      const abort = new AbortController(); const resolved = vi.fn(); const refreshed = vi.fn();
      bridge.subscribe(refreshed);
      const promise = bridge.load(identity, abort.signal).then(resolved);
      if (probe === "origin") deliver(data, "http://evil.test", source);
      if (probe === "source") deliver(data, "http://localhost:5173", {} as Window);
      if (probe === "extra") deliver({ ...data, referee_token: "forbidden" });
      if (probe === "version") deliver({ ...data, version: 2 });
      if (probe === "missing-version") {
        const { version: _version, ...missing } = data; deliver(missing);
      }
      if (probe === "outer-game") deliver({ ...data, game_id: "wrong" });
      if (probe === "identity") deliver({ ...data, timeline_rev: 99 });
      if (probe === "schema") deliver({ ...data, timeline: { ...timeline, clips: [] } });
      if (probe === "seats") {
        timeline.seats[1].seat = 0; deliver({ ...data, timeline });
      }
      if (probe === "count" || probe === "turn") {
        const overlay = timeline.clips.find((clip) => clip.track === "overlay");
        if (overlay?.track !== "overlay") throw new Error("Missing overlay");
        if (probe === "count") overlay.payload.cards_left["0"] += 1;
        else overlay.payload.turn_id = null;
        deliver({ ...data, timeline });
      }
      await settled(); expect(resolved).not.toHaveBeenCalled(); expect(refreshed).not.toHaveBeenCalled();
      deliver({ ...data, timeline: timelineCopy() }); await promise;
      expect(resolved).toHaveBeenCalledTimes(1); bridge.dispose();
    },
  );
  it("clones a delivered timeline and preserves exact game/rev cache separation", async () => {
    const { bridge, data, timeline, identity, deliver } = setup(); deliver();
    const cached = await bridge.load(identity, new AbortController().signal);
    timeline.seats[0].display_name = "mutated";
    expect(cached.seats[0].display_name).not.toBe("mutated");
    expect(Object.isFrozen(cached.clips)).toBe(true);
    const next = { ...identity, timeline_rev: 2 }; const abort = new AbortController();
    const ready = vi.fn(); const promise = bridge.load(next, abort.signal).then(ready);
    await settled(); expect(ready).not.toHaveBeenCalled();
    deliver({ ...data, ...next, timeline: { ...timelineCopy(), rev: 2 } });
    await promise; expect(ready).toHaveBeenCalledTimes(1); bridge.dispose();
  });
  it("independent opening remains waiting, with abort and listener cleanup", async () => {
    const { bridge, identity, postMessage, listeners } = setup(false);
    const abort = new AbortController(); const promise = bridge.load(identity, abort.signal);
    expect(postMessage).not.toHaveBeenCalled(); abort.abort();
    await expect(promise).rejects.toMatchObject({ name: "AbortError" });
    bridge.dispose(); bridge.dispose(); expect(listeners.size).toBe(0);
    await expect(bridge.load(identity, abort.signal)).rejects.toMatchObject({ name: "AbortError" });
  });
  it("rejects pending requests and detaches their abort listeners on disposal", async () => {
    const { bridge, identity } = setup(); const abort = new AbortController();
    const remove = vi.spyOn(abort.signal, "removeEventListener");
    const promise = bridge.load(identity, abort.signal); bridge.dispose();
    await expect(promise).rejects.toMatchObject({ name: "AbortError" });
    expect(remove).toHaveBeenCalledWith("abort", expect.any(Function));
  });
  it("discards cyclic structured-clone payloads without throwing from a message listener", () => {
    const timeline = timelineCopy(); const cyclic: Record<string, unknown> = {};
    cyclic.self = cyclic;
    const value = { ...timeline, clips: [...timeline.clips, {
      id: "cyclic", track: "sfx", event_seq: 0, start_ms: 0,
      duration_ms: 1, payload: cyclic,
    }] };
    expect(isStageTimeline(value)).toBe(false);
  });
});
