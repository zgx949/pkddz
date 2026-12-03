/** Frozen transport, calibration, race and lifetime probes use injected IO only. */
import { describe, expect, it, vi } from "vitest";
import type { Timeline } from "../../../src/shared/types";
import { decodeStageMessage, type TimelineIdentity } from "../../../src/table/overlay/contracts";
import { StageSync, localStageSocket } from "../../../src/table/frame/sync";
import { TestClock, TestSocket, deferred, playhead, settled, sample, timelineCopy } from "./test-support";

function setup(render = false) {
  const timeline = timelineCopy();
  const clock = new TestClock();
  const socket = new TestSocket();
  const loader = vi.fn(async () => timeline);
  const sync = new StageSync({ render, clock, socket: () => socket, loader });
  sync.start();
  const send = (patch: Parameters<typeof playhead>[0] = {}) => socket.message(playhead({
    game_id: timeline.game_id, ...patch,
  }));
  return { sync, timeline, clock, socket, loader, send };
}

describe("director-owned stage clock", () => {
  it("interpolates monotonically, pauses, resumes and seeks backwards", async () => {
    const { sync, clock, send } = setup();
    send({ t_ms: 1000, playing: true }); await settled();
    clock.advance(250); expect(sync.getSnapshot().state?.timeMs).toBe(1250);
    send({ t_ms: 1300, sent_at: clock.wall, playing: false });
    clock.advance(2000); expect(sync.getSnapshot().state?.timeMs).toBe(1300);
    send({ t_ms: 1300, sent_at: clock.wall, playing: true });
    clock.advance(100); expect(sync.getSnapshot().state?.timeMs).toBe(1400);
    send({ t_ms: 200, sent_at: clock.wall, playing: true });
    expect(sync.getSnapshot().state?.timeMs).toBe(200);
    sync.dispose(); expect(clock.frames.size).toBe(0);
  });
  it.each([0.5, 1, 2, 8])("honors %s× with sent_at latency once", async (rate) => {
    const { sync, clock, send } = setup();
    send({ playing: true, t_ms: 100, sent_at: 9900, rate }); await settled();
    expect(sync.getSnapshot().state?.timeMs).toBe(100 + 100 * rate);
    clock.advance(200);
    expect(sync.getSnapshot().state?.timeMs).toBe(100 + 300 * rate);
    sync.dispose();
  });
  it.each([99, 100, 101, -99, -100, -101])("corrects only beyond 100ms: %s", async (drift) => {
    const { sync, clock, send } = setup();
    send({ playing: true, t_ms: 1000 }); await settled(); clock.advance(200);
    send({ playing: true, t_ms: 1200 + drift, sent_at: clock.wall });
    expect(sync.getSnapshot().state?.timeMs).toBe(Math.abs(drift) > 100 ? 1200 + drift : 1200);
    sync.dispose();
  });
  it("keeps local interpolation stable through a wall-clock jump", async () => {
    const { sync, clock, send } = setup();
    send({ playing: true, t_ms: 1000 }); await settled(); clock.wall += 60000;
    clock.advance(100); expect(sync.getSnapshot().state?.timeMs).toBe(1100);
    sync.dispose();
  });
  it("has no local clock or scheduler in render mode, with exact arbitrary seek", async () => {
    const { sync, clock, send } = setup(true);
    send({ playing: true, t_ms: 1000, sent_at: 1, rate: 8 }); await settled();
    clock.advance(5000); expect(sync.getSnapshot().state?.timeMs).toBe(1000);
    sync.seek(500.5); expect(sync.getSnapshot().state?.timeMs).toBe(500.5);
    sync.seek(999999); expect(sync.getSnapshot().state?.timeMs).toBe(sample("base").timeline.duration_ms);
    sync.seek(-5); expect(sync.getSnapshot().state?.timeMs).toBe(0);
    expect(() => sync.seek(NaN)).toThrow();
    expect(clock.now).not.toHaveBeenCalled(); expect(clock.epoch).not.toHaveBeenCalled();
    expect(clock.request).not.toHaveBeenCalled(); sync.dispose();
  });
});

describe("stage-only identities and resources", () => {
  it("rejects event, malformed, extra, nonfinite, wrong rate and non-text messages", () => {
    const invalid: unknown[] = [null, {}, { ...playhead(), rate: 0.4 },
      { ...playhead(), playing: 1 }, { ...playhead(), timeline_rev: 0 },
      { ...playhead(), token: "forbidden" }, { type: "event", game_id: "g" }];
    invalid.forEach((value) => expect(decodeStageMessage(JSON.stringify(value))).toBeNull());
    expect(decodeStageMessage("{bad")).toBeNull();
    expect(decodeStageMessage(new ArrayBuffer(2))).toBeNull();
    expect(decodeStageMessage(JSON.stringify(playhead()).replace('"rate":1', '"rate":1e999'))).toBeNull();
  });
  it("ignores stale and duplicate playheads, old games and old revisions", async () => {
    const { sync, send, loader, timeline, socket } = setup();
    send({ t_ms: 1000, sent_at: 10010 }); await settled();
    send({ t_ms: 100, sent_at: 10000 }); send({ t_ms: 1000, sent_at: 10010 });
    send({ game_id: "old", t_ms: 9000, sent_at: 10020 });
    expect(sync.getSnapshot().state?.timeMs).toBe(1000);
    const rev2 = { ...timeline, rev: 2 }; loader.mockResolvedValue(rev2);
    send({ timeline_rev: 2, t_ms: 500, sent_at: 10020 }); await settled();
    send({ timeline_rev: 1, t_ms: 9000, sent_at: 10030 });
    expect(sync.getSnapshot().state?.timeMs).toBe(500);
    socket.message({ type: "load", game_id: timeline.game_id, timeline_rev: 2 });
    expect(loader).toHaveBeenCalledTimes(2); sync.dispose();
  });
  it("never applies an old asynchronous response to the next game/rev", async () => {
    const first = deferred<Timeline>(); const second = deferred<Timeline>();
    const clock = new TestClock(); const socket = new TestSocket();
    const loader = vi.fn().mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
    const sync = new StageSync({ render: false, clock, loader, socket: () => socket });
    sync.start(); socket.message(playhead({ game_id: "first" })); await settled();
    socket.message({ type: "load", game_id: "second", timeline_rev: 2 });
    socket.message(playhead({ game_id: "second", timeline_rev: 2, t_ms: 750 })); await settled();
    expect(loader.mock.calls[0]?.[1].aborted).toBe(true);
    second.resolve({ ...timelineCopy(), game_id: "second", rev: 2 }); await settled();
    first.resolve({ ...timelineCopy(), game_id: "first" }); await settled();
    expect(sync.getSnapshot().timeline?.game_id).toBe("second");
    expect(sync.getSnapshot().state?.timeMs).toBe(750); sync.dispose();
  });
  it("waits without showing an old rev, rejects mismatched or malformed loader output", async () => {
    const { sync, timeline, loader, send } = setup();
    send(); await settled(); const next = deferred<Timeline>(); loader.mockReturnValue(next.promise);
    send({ timeline_rev: 2, sent_at: 10001 }); await settled();
    expect(sync.getSnapshot().state).toBeNull();
    next.resolve(timeline); await settled(); expect(sync.getSnapshot().status).toBe("load-error");
    sync.dispose();
  });
  it("freezes on disconnect and removes every listener, frame and pending load", async () => {
    const { sync, clock, socket, send } = setup(); const callback = vi.fn();
    const unsubscribe = sync.subscribe(callback);
    send({ playing: true, t_ms: 1000 }); await settled(); clock.advance(100);
    socket.dispatchEvent(new Event("close")); clock.advance(1000);
    expect(sync.getSnapshot().state?.timeMs).toBe(1100);
    expect(sync.getSnapshot().status).toBe("disconnected");
    expect(clock.frames.size).toBe(0); unsubscribe(); sync.dispose(); sync.dispose();
    const count = callback.mock.calls.length; send({ t_ms: 5000, sent_at: 20000 });
    expect(callback).toHaveBeenCalledTimes(count); expect(socket.close).toHaveBeenCalledTimes(1);
    expect(socket.send).not.toHaveBeenCalled();
  });
  it("handles camera override/null without altering T29 camera or scores", async () => {
    const { sync, send, socket } = setup(); send(); await settled();
    const before = sync.getSnapshot().state;
    socket.message({ type: "camera_override", camera: "closeup_2" });
    expect(sync.getSnapshot().cameraOverride).toBe("closeup_2");
    expect(sync.getSnapshot().state).toBe(before);
    socket.message({ type: "camera_override", camera: null });
    expect(sync.getSnapshot().cameraOverride).toBeNull(); sync.dispose();
  });
  it("requires an explicit render assembly and loaded timeline for seek", () => {
    const { sync } = setup(); expect(() => sync.seek(0)).toThrow("render mode"); sync.dispose();
    const render = setup(true); expect(() => render.sync.seek(0)).toThrow("not loaded"); render.sync.dispose();
  });
  it("accepts source-ordered seeks sharing a millisecond, while ignoring exact duplicates", async () => {
    const { sync, send } = setup(); send({ t_ms: 1000 }); await settled();
    send({ t_ms: 500 }); expect(sync.getSnapshot().state?.timeMs).toBe(500);
    const before = sync.getSnapshot(); send({ t_ms: 500 });
    expect(sync.getSnapshot()).toBe(before); sync.dispose();
  });
  it("re-announces ready only when the receive socket opens and removes that hook on disposal", () => {
    const socket = new TestSocket(); const onOpen = vi.fn();
    const sync = new StageSync({ render: true, loader: async () => timelineCopy(),
      socket: () => socket, onOpen });
    sync.start(); sync.start(); expect(onOpen).not.toHaveBeenCalled();
    socket.dispatchEvent(new Event("open")); expect(onOpen).toHaveBeenCalledTimes(1);
    sync.dispose(); socket.dispatchEvent(new Event("open"));
    expect(onOpen).toHaveBeenCalledTimes(1);
  });
  it("aborts in-flight loading on unmount and ignores the final response", async () => {
    const socket = new TestSocket(); const pending = deferred<Timeline>();
    const loader = vi.fn((_identity: Readonly<TimelineIdentity>, _signal: AbortSignal) => pending.promise);
    const sync = new StageSync({ render: true, loader, socket: () => socket });
    sync.start(); socket.message(playhead()); await settled();
    const signal = loader.mock.calls[0]?.[1];
    sync.dispose(); expect(signal?.aborted).toBe(true);
    const before = sync.getSnapshot(); pending.resolve(timelineCopy()); await settled();
    expect(sync.getSnapshot()).toBe(before); expect(socket.close).toHaveBeenCalledTimes(1);
  });
  it("retains disconnection after a pending matching Timeline arrives", async () => {
    const socket = new TestSocket(); const pending = deferred<Timeline>();
    const timeline = timelineCopy(); const clock = new TestClock();
    const sync = new StageSync({ render: false, clock, loader: () => pending.promise,
      socket: () => socket });
    sync.start(); socket.message(playhead({ game_id: timeline.game_id, playing: true, t_ms: 200 }));
    await settled(); clock.advance(100); socket.dispatchEvent(new Event("error"));
    pending.resolve(timeline); await settled();
    expect(sync.getSnapshot().status).toBe("disconnected");
    expect(sync.getSnapshot().playing).toBe(false);
    expect(sync.getSnapshot().state?.timeMs).toBe(300);
    expect(clock.frames.size).toBe(0); sync.dispose();
  });
  it("opens only the exact local stage role and sync protocol, without auth fields", () => {
    const constructor = vi.fn(function () { return new TestSocket(); });
    vi.stubGlobal("WebSocket", constructor);
    const location = new URL("https://[::1]:8443/stage?render=1");
    localStageSocket(location as unknown as Location);
    const args = constructor.mock.calls[0] as unknown as [URL, string];
    expect(args[0].href).toBe("wss://[::1]:8443/ws/sync?role=stage");
    expect(args[1]).toBe("pkddz-sync.v1"); vi.unstubAllGlobals();
  });
  it("refuses non-local socket origins without opening a connection", () => {
    expect(localStageSocket(new URL("https://example.com") as unknown as Location)).toBeNull();
    expect(localStageSocket(new URL("file:///stage") as unknown as Location)).toBeNull();
  });
});
