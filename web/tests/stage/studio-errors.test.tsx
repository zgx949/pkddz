/** Layout errors notify the outer root after invalidating the local submitter. */
import { describe, expect, it, vi } from "vitest";
import { Group, OrthographicCamera, PerspectiveCamera, Scene } from "three";
import { Studio } from "../../src/stage/render/Studio";
import { createPlaceholder } from "../../src/stage/characters/placeholder";
import { createSceneAssets } from "../../src/stage/render/scene-assets";
import { sceneTimeline } from "./test-support";

const hooks = vi.hoisted(() => ({ layout: vi.fn(), ref: vi.fn(), three: vi.fn() }));
vi.mock("react", async (original) => ({
  ...await original<typeof import("react")>(),
  useLayoutEffect: hooks.layout, useRef: hooks.ref,
}));
vi.mock("@react-three/fiber", () => ({ useThree: hooks.three }));

describe("R3F layout error return channel", () => {
  it.each(["camera", "ready"])("cleans locally and reports %s errors", (mode) => {
    const rig = createPlaceholder(0); const assets = createSceneAssets([rig]);
    const dispose = vi.spyOn(assets, "dispose");
    const error = new Error("ready callback failed"); const onError = vi.fn();
    let camera: PerspectiveCamera | OrthographicCamera = new PerspectiveCamera();
    if (mode === "camera") camera = new OrthographicCamera();
    hooks.ref.mockReturnValue({ current: new Group() });
    hooks.three.mockReturnValue({ camera, scene: new Scene(), gl: {} });
    hooks.layout.mockClear();
    Studio({ rigs: [rig], seats: [sceneTimeline().seats[0]], assets, onError,
      ready: () => { throw error; } });
    const setup = hooks.layout.mock.calls[0]![0] as () => () => void;
    expect(() => setup()()).not.toThrow();
    expect(onError).toHaveBeenCalledOnce(); expect(dispose).toHaveBeenCalled();
    expect(rig.scene.getObjectByName("landlord-hat")).toBeUndefined();
    if (mode === "camera") {
      expect(onError.mock.calls[0]![0]).toBeInstanceOf(TypeError);
    }
    if (mode === "ready") expect(onError.mock.calls[0]![0]).toBe(error);
    rig.dispose();
  });
});
