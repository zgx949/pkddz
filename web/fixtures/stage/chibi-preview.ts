/** Explicit pose preview; no autonomous clock or shared GPU image allocations. */
import {
  AmbientLight, Color, DirectionalLight, PerspectiveCamera, Scene, WebGLRenderer,
} from "three";
import type { AnimName } from "../../src/shared/types";
import { evaluate } from "../../src/timeline/evaluate";
import { faceChibiCamera, loadChibiRig } from "../../src/stage/characters/chibi";
import type { ChibiKind } from "../../src/stage/characters/chibi-assets";
import type { CharacterRig } from "../../src/stage/characters/placeholder";
import { chibiTimeline } from "./chibi-data";

/** All state is owned by the returned preview instance, including late loads. */
export function createChibiPreview(canvas: HTMLCanvasElement) {
  const renderer = new WebGLRenderer({ canvas, antialias: true,
    preserveDrawingBuffer: true });
  renderer.setPixelRatio(1); renderer.setSize(1920, 1080);
  const scene = new Scene(); scene.background = new Color("#153b36");
  const camera = new PerspectiveCamera(42, 16 / 9, 0.1, 100);
  camera.position.set(0, 1.5, 4.6); camera.lookAt(0, 1.4, 0);
  scene.add(new AmbientLight(0xffffff, 1.5));
  const light = new DirectionalLight(0xfff0dc, 2); light.position.set(2, 5, 3);
  scene.add(light);
  let rig: CharacterRig | undefined; let disposed = false; let generation = 0;
  return { canvas, renderer, scene, camera,
    async pose(kind: ChibiKind, anim: AnimName, progress: number, timeMs = 620) {
      if (disposed) throw new Error("Preview disposed");
      const request = ++generation;
      if (rig?.scene.userData.chibi !== kind) {
        rig?.scene.removeFromParent(); rig?.dispose(); rig = undefined;
        const loaded = await loadChibiRig(kind);
        if (disposed || request !== generation) { loaded.dispose(); return; }
        rig = loaded; scene.add(rig.scene);
      }
      const state = evaluate(chibiTimeline(), 0).characters[0];
      rig.apply({ ...state, anim, progress, mouthOpen: 0.35 }, timeMs);
      faceChibiCamera(rig, camera); scene.updateMatrixWorld(true);
      renderer.render(scene, camera); renderer.getContext().finish();
    },
    dispose() {
      if (disposed) return;
      disposed = true; rig?.scene.removeFromParent(); rig?.dispose();
      renderer.dispose(); renderer.forceContextLoss();
    },
  };
}
