/** Actual jsdom/no-WebGL behavior through the original StagePage boundary. */
import { act, render, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { StagePage } from "../../src/pages/StagePage";
import { TestClock, TestSocket, playhead, timelineCopy } from "../table/overlay/test-support";
import { createRenderer, WebGLUnavailable } from "../../src/stage/render/renderer";

describe("2D fallback and HTML canvas placement", () => {
  it("reports absent WebGL2 without invoking unsupported jsdom context APIs", () => {
    expect(() => createRenderer(document.createElement("canvas"))).toThrow(
      WebGLUnavailable,
    );
  });
  it("preserves 2D and __seek without WebGL", async () => {
    const timeline = timelineCopy();
    const socket = new TestSocket();
    const clock = new TestClock();
    const page = render(
      <StagePage
        search="?render=1"
        loader={async () => timeline}
        socket={() => socket}
        clock={clock}
      />,
    );
    await act(async () => socket.message(playhead({ game_id: timeline.game_id })));
    await waitFor(() =>
      expect(page.container.querySelector(".stage-overlay")).not.toBeNull(),
    );
    await waitFor(() =>
      expect(page.container.querySelector(".stage-scene-layer")).toBeNull(),
    );
    expect(page.container.querySelectorAll(".stage-seat")).toHaveLength(3);
    expect(page.container.querySelector("foreignObject canvas")).toBeNull();
    act(() => window.__seek!(100));
    expect(page.container.querySelector(".stage-canvas")).not.toBeNull();
    expect(clock.request).not.toHaveBeenCalled();
    page.unmount();
    expect(window.__seek).toBeUndefined();
  });
});
