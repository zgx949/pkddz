/** Substitute renderer proves layout-effect submission, teardown and load races. */
import { act, render, waitFor } from "@testing-library/react";
import { Component, type ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";
import { evaluate } from "../../src/timeline/evaluate";
import { SceneBackground } from "../../src/stage/render/SceneBackground";
import { mountStudio } from "../../src/stage/render/renderer";
import { loadRigs } from "../../src/stage/characters/rigs";
import { createPlaceholder } from "../../src/stage/characters/placeholder";
import { sceneTimeline } from "./test-support";

vi.mock("../../src/stage/render/renderer", () => ({
  mountStudio: vi.fn(),
  WebGLUnavailable: class extends Error {},
}));
vi.mock("../../src/stage/characters/rigs", () => ({ loadRigs: vi.fn() }));

describe("explicit commit and resource lifetime", () => {
  it("commits each seek synchronously outside SVG", async () => {
    const timeline = sceneTimeline();
    const rig = createPlaceholder(0);
    const dispose = vi.spyOn(rig, "dispose");
    const submit = vi.fn();
    const release = vi.fn();
    vi.mocked(loadRigs).mockResolvedValue([rig]);
    vi.mocked(mountStudio).mockImplementation((_canvas, _rigs, _seats, ready) => {
      ready({ submit });
      return release;
    });
    const props = { seats: timeline.seats, state: evaluate(timeline, 0) };
    const view = render(
      <main>
        <SceneBackground {...props} />
        <svg />
      </main>,
    );
    await waitFor(() => expect(submit).toHaveBeenCalledOnce());
    expect(view.container.querySelector("canvas")!.closest("svg")).toBeNull();
    const raf = vi.spyOn(window, "requestAnimationFrame");
    [900, 20, 500, 0, 900].forEach((time) => {
      view.rerender(
        <main>
          <SceneBackground {...props} state={evaluate(timeline, time)} />
          <svg />
        </main>,
      );
      expect(submit.mock.lastCall![0].timeMs).toBe(time);
    });
    expect(raf).not.toHaveBeenCalled();
    view.unmount();
    expect(dispose).toHaveBeenCalledOnce();
    expect(release).toHaveBeenCalledOnce();
  });
  it("releases late loads without mounting a renderer", async () => {
    vi.mocked(mountStudio).mockClear();
    let finish!: (rigs: ReturnType<typeof createPlaceholder>[]) => void;
    vi.mocked(loadRigs).mockReturnValue(
      new Promise((resolve) => {
        finish = resolve;
      }),
    );
    const rig = createPlaceholder(1);
    const dispose = vi.spyOn(rig, "dispose");
    const timeline = sceneTimeline();
    const view = render(
      <SceneBackground state={evaluate(timeline, 0)} seats={timeline.seats} />,
    );
    view.unmount();
    await act(async () => finish([rig]));
    expect(dispose).toHaveBeenCalledOnce();
    expect(mountStudio).not.toHaveBeenCalled();
  });
  it("removes 3D on model failure and reports the real reason", async () => {
    const error = new Error("synthetic model failed");
    const logged = vi.spyOn(console, "error").mockImplementation(() => {});
    vi.mocked(loadRigs).mockRejectedValue(error);
    const timeline = sceneTimeline();
    const view = render(
      <SceneBackground state={evaluate(timeline, 0)} seats={timeline.seats} />,
    );
    await waitFor(() => expect(logged).toHaveBeenCalledWith(expect.any(String), error));
    expect(view.container.querySelector("canvas")).toBeNull();
  });
  it("restores 2D and releases resources on context loss", async () => {
    const rig = createPlaceholder(0);
    const dispose = vi.spyOn(rig, "dispose");
    const release = vi.fn();
    vi.mocked(loadRigs).mockResolvedValue([rig]);
    vi.mocked(mountStudio).mockImplementation((_canvas, _rigs, _seats, ready) => {
      ready({ submit: vi.fn() });
      return release;
    });
    const timeline = sceneTimeline();
    const view = render(
      <SceneBackground state={evaluate(timeline, 0)} seats={timeline.seats} />,
    );
    await waitFor(() =>
      expect(view.container.querySelector('[data-ready="true"]')).not.toBeNull(),
    );
    act(() =>
      view.container
        .querySelector("canvas")!
        .dispatchEvent(new Event("webglcontextlost")),
    );
    expect(view.container.querySelector("canvas")).toBeNull();
    expect(release).toHaveBeenCalledOnce();
    expect(dispose).toHaveBeenCalledOnce();
  });
  it("falls back on frame failure while preserving the error", async () => {
    const error = new Error("synthetic frame failed");
    const logged = vi.spyOn(console, "error").mockImplementation(() => {});
    vi.mocked(loadRigs).mockResolvedValue([createPlaceholder(0)]);
    vi.mocked(mountStudio).mockImplementation((_canvas, _rigs, _seats, ready) => {
      ready({
        submit: () => {
          throw error;
        },
      });
      return vi.fn();
    });
    const timeline = sceneTimeline();
    const view = render(
      <SceneBackground state={evaluate(timeline, 0)} seats={timeline.seats} />,
    );
    await waitFor(() => expect(logged).toHaveBeenCalledWith(expect.any(String), error));
    expect(view.container.querySelector("canvas")).toBeNull();
  });
  it("propagates safety errors to the owning React boundary", async () => {
    const security = new DOMException("synthetic rejected asset", "SecurityError");
    let caught: Error | undefined;
    class Boundary extends Component<{ children: ReactNode }, { failed: boolean }> {
      state = { failed: false };
      static getDerivedStateFromError() {
        return { failed: true };
      }
      componentDidCatch(error: Error) {
        caught = error;
      }
      render() {
        if (this.state.failed) return <p>Rejected unsafe configuration</p>;
        return this.props.children;
      }
    }
    vi.spyOn(console, "error").mockImplementation(() => {});
    vi.mocked(loadRigs).mockRejectedValue(security);
    const timeline = sceneTimeline();
    const view = render(
      <Boundary>
        <SceneBackground state={evaluate(timeline, 0)} seats={timeline.seats} />
      </Boundary>,
    );
    await waitFor(() => expect(caught).toBe(security));
    expect(view.container.textContent).toBe("Rejected unsafe configuration");
  });
});
