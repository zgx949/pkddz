/** Five camera endpoints/transitions and six effect objects remain seek invariant. */
import { describe, expect, it, vi } from "vitest";
import { Group, PerspectiveCamera } from "three";
import { evaluate } from "../../src/timeline/evaluate";
import type { CameraPreset } from "../../src/shared/types";
import { applyCamera, CAMERA_POSES } from "../../src/stage/render/camera";
import { applyEffects, EFFECTS } from "../../src/stage/environment/effects";
import { sceneTimeline } from "./test-support";

describe("five deterministic cameras", () => {
  it.each(Object.keys(CAMERA_POSES) as CameraPreset[])(
    "holds %s at transition end",
    (preset) => {
      const camera = new PerspectiveCamera();
      const state = evaluate(sceneTimeline(), 0).camera;
      applyCamera(camera, { ...state, preset, transitionProgress: 1 }, null);
      expect(camera.position.toArray()).toEqual(CAMERA_POSES[preset].position);
      const endpoint = camera.matrixWorld.toArray();
      applyCamera(camera, { ...state, preset: "top", transitionProgress: 0.8 }, null);
      applyCamera(camera, { ...state, preset, transitionProgress: 1 }, null);
      expect(camera.matrixWorld.toArray()).toEqual(endpoint);
    },
  );
  it("interpolates source/target, holds overrides, and reverses exactly", () => {
    const camera = new PerspectiveCamera();
    const state = evaluate(sceneTimeline(), 0).camera;
    const half = { ...state, preset: "top" as const, transitionProgress: 0.5 };
    applyCamera(camera, half, null);
    expect(camera.position.y).toBeCloseTo((5.1 + 11.8) / 2);
    const middle = camera.matrixWorld.toArray();
    applyCamera(camera, half, "closeup_2");
    expect(camera.position.toArray()).toEqual(CAMERA_POSES.closeup_2.position);
    applyCamera(camera, half, null);
    expect(camera.matrixWorld.toArray()).toEqual(middle);
    applyCamera(camera, { ...half, transitionProgress: 0 }, null);
    expect(camera.position.toArray()).toEqual(CAMERA_POSES.wide.position);
  });
});

describe("six deterministic effects", () => {
  it.each(EFFECTS)("samples %s without clock/random history", (fx) => {
    const timeline = sceneTimeline();
    timeline.clips.push({
      id: "fx",
      event_seq: 1,
      track: "fx",
      start_ms: 100,
      duration_ms: 1000,
      payload: { fx },
    });
    const group = new Group();
    const dispose = vi.fn();
    applyEffects(group, evaluate(timeline, 350), dispose);
    group.updateMatrixWorld(true);
    const first = group.children[0]!.matrix.toArray();
    const position = group.children[0]!.position.toArray();
    applyEffects(group, evaluate(timeline, 900), dispose);
    applyEffects(group, evaluate(timeline, 350), dispose);
    group.updateMatrixWorld(true);
    expect(group.children).toHaveLength(1);
    expect(group.children[0]!.name).toBe(fx);
    expect(group.children[0]!.position.toArray()).toEqual(position);
    expect(group.children[0]!.matrix.toArray()).toEqual(first);
    applyEffects(group, evaluate(timeline, 1100), dispose);
    expect(group.children).toHaveLength(0);
    expect(dispose).toHaveBeenCalledOnce();
  });
  it("retains overlapping effects and releases expired objects", () => {
    const timeline = sceneTimeline();
    timeline.clips.push(
      ...["a", "b"].map((id) => ({
        id,
        event_seq: 1,
        track: "fx" as const,
        start_ms: 0,
        duration_ms: 1000,
        payload: { fx: "bomb" as const },
      })),
    );
    const group = new Group();
    const dispose = vi.fn();
    applyEffects(group, evaluate(timeline, 200), dispose);
    expect(group.children).toHaveLength(2);
    applyEffects(group, evaluate(timeline, 1000), dispose);
    expect(dispose).toHaveBeenCalledTimes(2);
  });
});
