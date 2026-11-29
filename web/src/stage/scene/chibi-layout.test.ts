/** Project real standee transforms into the committed HUD's reserved regions. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Box3, Group, PerspectiveCamera, Vector3, type Object3D } from "three";
import type { AnimName, CameraPreset, SeatIndex } from "../../shared/types";
import { evaluate } from "../../timeline/evaluate";
import { applyCamera } from "./camera";
import { CHIBIS } from "./chibi-assets";
import { faceChibiCamera, loadChibiRig } from "./chibi";
import { createDecorations } from "./decorations";
import { applyEffects, disposeEffects } from "./effects";
import { SEAT_POSITIONS } from "./placeholder";
import { character, sceneTimeline } from "./test-support";

class CompletedImage {
  onload: (() => void) | null = null;
  set src(_value: string) { queueMicrotask(() => this.onload!()); }
}
beforeEach(() => vi.stubGlobal("Image", CompletedImage));
afterEach(() => vi.unstubAllGlobals());
const CAMERAS: CameraPreset[] = [
  "wide", "top", "closeup_0", "closeup_1", "closeup_2",
];
const MOTIONS: AnimName[] = [
  "idle", "think", "play_card", "smug", "shocked", "win", "lose",
];
const PHASES = [0.1, 0.25, 0.5, 0.75, 0.9];
const TARGETS: Record<CameraPreset, readonly SeatIndex[]> = {
  wide: [0, 1, 2], top: [0, 1, 2], closeup_0: [0], closeup_1: [1], closeup_2: [2],
};

function projection(points: Vector3[], camera: PerspectiveCamera) {
  return new Box3().setFromPoints(points.map((point) => {
    const screen = point.clone().project(camera);
    return new Vector3((screen.x + 1) * 960, (1 - screen.y) * 540, 0);
  }));
}

function corners(box: Box3): Vector3[] {
  return [box.min.x, box.max.x].flatMap((x) =>
    [box.min.y, box.max.y].flatMap((y) =>
      [box.min.z, box.max.z].map((z) => new Vector3(x, y, z))));
}

function face(body: Object3D, camera: PerspectiveCamera) {
  // Union of the five images' eyes and mouths, in the registered 2.65-unit square.
  return projection([[-0.48, 1.12], [0.48, 1.12], [-0.48, 1.72], [0.48, 1.72]]
    .map(([x, y]) => body.localToWorld(new Vector3(x, y, 0.02))), camera);
}

describe("five-camera artwork safety", () => {
  it.each(CAMERAS)("keeps every required %s face and hat clear in seven poses",
    async (preset) => {
      const camera = new PerspectiveCamera(42, 16 / 9, 0.1, 100);
      applyCamera(camera, evaluate(sceneTimeline(), 0).camera, preset);
      for (const kind of CHIBIS) {
        const rig = await loadChibiRig(kind);
        const decoration = createDecorations([rig]);
        for (const seat of TARGETS[preset]) {
          rig.scene.position.fromArray(SEAT_POSITIONS[seat]);
          for (const anim of MOTIONS) {
            for (const progress of PHASES) {
              rig.apply(character(anim, progress), progress * 1000);
              faceChibiCamera(rig, camera); rig.scene.updateMatrixWorld(true);
              const bounds = face(rig.scene.getObjectByName("bodyPivot")!, camera);
              const label = `${preset}/${kind}/${seat}/${anim}/${progress}`;
              expect(bounds.min.x, label).toBeGreaterThan(490);
              expect(bounds.max.x, label).toBeLessThan(1430);
              expect(bounds.min.y, label).toBeGreaterThan(305);
              expect(bounds.max.y, label).toBeLessThan(620);
              const hat = projection(corners(new Box3().setFromObject(
                decoration.hats[0]!, true)), camera);
              expect(hat.min.y, label).toBeGreaterThan(296);
              expect(hat.max.y, label).toBeLessThan(615);
              if (preset === "wide" || preset === "top") {
                expect(bounds.max.y, label).toBeLessThan(498);
              }
              if (preset === "closeup_1") {
                expect(bounds.max.x, label).toBeLessThan(720);
              }
              if (preset === "closeup_0" || preset === "closeup_2") {
                expect(bounds.min.x, label).toBeGreaterThan(1200);
              }
            }
          }
        }
        decoration.dispose(); rig.dispose();
      }
    },
  );
  it.each(CAMERAS)("keeps every plane phase away from %s eyes and mouths",
    async (preset) => {
      const camera = new PerspectiveCamera(42, 16 / 9, 0.1, 100);
      applyCamera(camera, evaluate(sceneTimeline(), 0).camera, preset);
      const rig = await loadChibiRig("deepseek"); const root = new Group();
      const timeline = sceneTimeline();
      timeline.clips.push({ id: "plane", event_seq: 1, track: "fx", start_ms: 0,
        duration_ms: 1000, payload: { fx: "plane" } });
      for (const progress of PHASES) {
        applyEffects(root, evaluate(timeline, progress * 1000), disposeEffects);
        root.updateMatrixWorld(true);
        const plane = projection(corners(new Box3().setFromObject(root, true)), camera);
        for (const seat of TARGETS[preset]) {
          rig.scene.position.fromArray(SEAT_POSITIONS[seat]);
          rig.apply(character("idle", progress), progress * 1000);
          faceChibiCamera(rig, camera); rig.scene.updateMatrixWorld(true);
          const bounds = face(rig.scene.getObjectByName("bodyPivot")!, camera);
          expect(plane.intersectsBox(bounds), `${preset}/${seat}/${progress}`)
            .toBe(false);
        }
      }
      disposeEffects(root); rig.dispose();
    },
  );
});
