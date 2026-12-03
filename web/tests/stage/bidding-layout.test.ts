import { Box3, Group, PerspectiveCamera, Vector3 } from "three";
import { expect, it } from "vitest";
import type { CameraPreset } from "../../src/shared/types";
import { evaluate } from "../../src/timeline/evaluate";
import { applyCamera } from "../../src/stage/render/camera";
import { applyEffects, disposeEffects } from "../../src/stage/environment/effects";
import { sceneTimeline } from "./test-support";
const CAMERAS: CameraPreset[] = ["wide", "top", "closeup_0", "closeup_1", "closeup_2"];
function screenBounds(box: Box3, camera: PerspectiveCamera) {
  const points = [box.min.x, box.max.x].flatMap((x) =>
    [box.min.y, box.max.y].flatMap((y) => [box.min.z, box.max.z]
      .map((z) => new Vector3(x, y, z).project(camera))));
  return new Box3().setFromPoints(points.map((point) =>
    new Vector3((point.x + 1) * 960, (1 - point.y) * 540, 0)));
}
it.each(CAMERAS)("keeps the real plane in y124..166 for 202 %s phases", (preset) => {
  const timeline = sceneTimeline();
  timeline.clips.push({ id: "s3-plane", event_seq: 1, track: "fx", start_ms: 0,
    duration_ms: 1000, payload: { fx: "plane" } });
  const camera = new PerspectiveCamera(42, 16 / 9, .1, 100);
  applyCamera(camera, evaluate(timeline, 0).camera, preset);
  const root = new Group();
  const positions: number[] = [];
  for (const step of Array.from({ length: 202 }, (_, index) => index)) {
    const state = evaluate(timeline, step * 999 / 201);
    applyEffects(root, state, disposeEffects);
    root.updateMatrixWorld(true);
    const box = screenBounds(new Box3().setFromObject(root, true), camera);
    expect(box.min.y).toBeGreaterThan(124);
    expect(box.max.y).toBeLessThan(166);
    expect(box.max.x - box.min.x).toBeGreaterThan(50);
    positions.push(box.min.x);
  }
  expect(Math.max(...positions) - Math.min(...positions)).toBeGreaterThan(450);
  disposeEffects(root);
});
