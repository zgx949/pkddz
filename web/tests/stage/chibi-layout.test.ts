/** Project real standee transforms into the committed HUD's reserved regions. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Box3, Group, PerspectiveCamera, Vector3, type Object3D } from "three";
import type { AnimName, CameraPreset, SeatIndex } from "../../src/shared/types";
import { evaluate } from "../../src/timeline/evaluate";
import { applyCamera } from "../../src/stage/render/camera";
import { CHIBIS } from "../../src/stage/characters/chibi-assets";
import { faceChibiCamera, loadChibiRig } from "../../src/stage/characters/chibi";
import { createDecorations } from "../../src/stage/environment/decorations";
import { applyEffects, disposeEffects } from "../../src/stage/environment/effects";
import { SEAT_POSITIONS } from "../../src/stage/characters/placeholder";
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

describe("plane avoids the committed HUD pattern", () => {
  it.each(CAMERAS)("keeps the entire %s flight above HUD and every seat",
    async (preset) => {
      const camera = new PerspectiveCamera(42, 16 / 9, 0.1, 100);
      applyCamera(camera, evaluate(sceneTimeline(), 0).camera, preset);
      const timeline = sceneTimeline(); const root = new Group();
      timeline.clips.push({ id: "plane", event_seq: 1, track: "fx", start_ms: 0,
        duration_ms: 1000, payload: { fx: "plane" } });
      const pattern = new Box3(new Vector3(720, 498, -1),
        new Vector3(1200, 619, 1));
      const occupied: Box3[] = [];
      for (const seat of [0, 1, 2] as const) {
        const rig = await loadChibiRig("deepseek");
        const decoration = createDecorations([rig]);
        rig.scene.position.fromArray(SEAT_POSITIONS[seat]);
        for (const anim of MOTIONS) for (const progress of PHASES) {
          rig.apply(character(anim, progress), progress * 1000);
          faceChibiCamera(rig, camera); rig.scene.updateMatrixWorld(true);
          occupied.push(face(rig.scene.getObjectByName("bodyPivot")!, camera));
          occupied.push(projection(corners(new Box3().setFromObject(
            decoration.hats[0]!, true)), camera));
          const body = rig.scene.getObjectByName("bodyPivot")!;
          occupied.push(projection([[-1.325, 0], [1.325, 0],
            [-1.325, 2.65], [1.325, 2.65]]
            .map(([x, y]) => body.localToWorld(new Vector3(x, y, 0.02))),
          camera));
        }
        decoration.dispose(); rig.dispose();
      }
      const phases = [0.5, ...Array.from({ length: 200 }, (_, i) => i / 200),
        0.999];
      const centers: number[] = [];
      for (const progress of phases) {
        applyEffects(root, evaluate(timeline, progress * 1000), disposeEffects);
        root.updateMatrixWorld(true);
        const plane = projection(corners(new Box3().setFromObject(root, true)),
          camera);
        const label = `${preset}/${progress}`;
        expect(plane.intersectsBox(pattern), label).toBe(false);
        // Bottom cards end at y=123; the recorder begins at y=166.
        expect(plane.min.y, label).toBeGreaterThan(124);
        expect(plane.max.y, label).toBeLessThan(166);
        expect(plane.min.x, label).toBeGreaterThan(0);
        expect(plane.max.x, label).toBeLessThan(1920);
        expect(plane.max.x - plane.min.x, label).toBeGreaterThan(50);
        expect(occupied.some((bounds) => plane.intersectsBox(bounds)), label)
          .toBe(false);
        centers.push(plane.getCenter(new Vector3()).x);
      }
      expect(Math.max(...centers) - Math.min(...centers)).toBeGreaterThan(450);
      disposeEffects(root);
    },
  );
});
