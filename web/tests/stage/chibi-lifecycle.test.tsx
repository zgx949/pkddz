/** Real image decoding races are owned by useStudio even before a WebGL mount. */
import { act, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { evaluate } from "../../src/timeline/evaluate";
import { SceneBackground } from "../../src/stage/render/SceneBackground";
import { mountStudio } from "../../src/stage/render/renderer";
import { sceneTimeline } from "./test-support";
import { ToonModel } from "../../src/stage/characters/toon";

vi.mock("../../src/stage/render/renderer", () => ({
  mountStudio: vi.fn(), WebGLUnavailable: class extends Error {},
}));
class DeferredImage {
  static pending: DeferredImage[] = [];
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  set src(_value: string) { DeferredImage.pending.push(this); }
}
beforeEach(() => {
  DeferredImage.pending = []; vi.stubGlobal("Image", DeferredImage);
  vi.mocked(mountStudio).mockClear();
});
afterEach(() => vi.unstubAllGlobals());

describe("pending PNG ownership at unmount", () => {
  it("handles R3F onError and releases the outer owner once", async () => {
    const release = vi.fn();
    const disposed = vi.spyOn(ToonModel.prototype, "dispose");
    let onError!: (failure: unknown) => void;
    vi.mocked(mountStudio).mockImplementation((_canvas, _rigs, _seats, ready, fail) => {
      onError = fail!; ready({ submit: vi.fn() }); return release;
    });
    const logged = vi.spyOn(console, "error").mockImplementation(() => {});
    const timeline = sceneTimeline();
    timeline.seats.forEach((seat) => { seat.character = "bot"; });
    const view = render(<SceneBackground state={evaluate(timeline, 0)}
      seats={timeline.seats} />);
    await act(async () => DeferredImage.pending.forEach((image) => image.onload!()));
    const error = new Error("R3F layout callback failed");
    act(() => onError(error));
    expect(view.container.querySelector("canvas")).toBeNull();
    expect(release).toHaveBeenCalledOnce(); expect(disposed).toHaveBeenCalledTimes(3);
    expect(logged).toHaveBeenCalledWith(expect.any(String), error);
    view.unmount(); expect(disposed).toHaveBeenCalledTimes(3);
  });
  it.each(["success", "failure"])("cleans a late image %s", async (mode) => {
    const disposals: ReturnType<typeof vi.spyOn>[] = [];
    const own = ToonModel.prototype.own;
    vi.spyOn(ToonModel.prototype, "own").mockImplementation(function(
      this: ToonModel, resource,
    ) { disposals.push(vi.spyOn(resource, "dispose"));
      return own.call(this, resource); });
    const timeline = sceneTimeline();
    timeline.seats.forEach((seat) => { seat.character = "bot"; });
    const logged = vi.spyOn(console, "error").mockImplementation(() => {});
    const view = render(<SceneBackground state={evaluate(timeline, 0)}
      seats={timeline.seats} />);
    expect(DeferredImage.pending).toHaveLength(3); view.unmount();
    await act(async () => {
      DeferredImage.pending.forEach((image, index) => {
        if (mode === "failure" && index === 1) { image.onerror!(); return; }
        image.onload!();
      });
    });
    expect(mountStudio).not.toHaveBeenCalled();
    expect(disposals.length).toBeGreaterThan(10);
    disposals.forEach((dispose) => expect(dispose).toHaveBeenCalledOnce());
    if (mode === "success") expect(logged).not.toHaveBeenCalled();
    if (mode === "failure") expect(logged).toHaveBeenCalledOnce();
  });
});
