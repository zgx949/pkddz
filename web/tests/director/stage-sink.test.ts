import { describe, expect, it, vi } from "vitest";
import { WindowStageSink } from "../../src/director/preview/stage-sink";
import { sample } from "./test-support";

describe("private same-origin window bootstrap", () => {
  it("requires exact ready keys, same origin, registered live Window and matching rev", () => {
    const child = { closed: false, postMessage: vi.fn() } as unknown as Window;
    vi.spyOn(window, "open").mockReturnValue(child);
    const sink = new WindowStageSink();
    sink.onReady = vi.fn();
    sink.publish(sample.timeline);
    sink.open();
    const ready = {
      type: "pkddz:stage:ready",
      version: 1,
      game_id: null,
      timeline_rev: null,
    };
    const receive = (
      data: unknown,
      origin = window.location.origin,
      source = child,
    ) =>
      window.dispatchEvent(
        new MessageEvent("message", { data, origin, source }),
      );
    receive(ready, "https://evil.example");
    receive(ready, window.location.origin, {} as Window);
    receive({ ...ready, token: "secret" });
    receive({ ...ready, version: 2 });
    receive({ ...ready, game_id: "g" });
    receive({ ...ready, game_id: sample.timeline.game_id, timeline_rev: 99 });
    expect(child.postMessage).not.toHaveBeenCalled();
    receive(ready);
    expect(child.postMessage).toHaveBeenCalledExactlyOnceWith(
      {
        type: "pkddz:stage:timeline",
        version: 1,
        game_id: sample.timeline.game_id,
        timeline_rev: 1,
        timeline: sample.timeline,
      },
      window.location.origin,
    );
    expect(sink.onReady).toHaveBeenCalledOnce();
    sink.publish(sample.combined);
    expect(child.postMessage).toHaveBeenLastCalledWith(
      expect.objectContaining({ timeline_rev: 2 }),
      window.location.origin,
    );
    sink.clear();
    const count = vi.mocked(child.postMessage).mock.calls.length;
    receive(ready);
    expect(child.postMessage).toHaveBeenCalledTimes(count);
    sink.publish(sample.timeline);
    Object.defineProperty(child, "closed", { value: true });
    receive(ready);
    expect(sink.onReady).toHaveBeenCalledOnce();
    sink.dispose();
  });
  it("cleans its listener and can remount under StrictMode", () => {
    const child = { closed: false, postMessage: vi.fn() } as unknown as Window;
    vi.spyOn(window, "open").mockReturnValue(child);
    const sink = new WindowStageSink();
    sink.open();
    sink.dispose();
    sink.open();
    sink.publish(sample.timeline);
    expect(child.postMessage).toHaveBeenCalledOnce();
    sink.dispose();
  });
});
