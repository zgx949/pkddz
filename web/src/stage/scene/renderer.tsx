/** The only WebGL boundary: fixed 1920×1080, R3F never-loop, explicit submit only. */
import { createRoot, extend } from "@react-three/fiber";
import * as THREE from "three";
import type { SeatPresentation } from "../../shared/types";
import type { Immutable } from "../../timeline/state";
import type { CharacterRig } from "./placeholder";
import { Studio, type FrameSubmitter } from "./Studio";

extend(THREE);
export class WebGLUnavailable extends Error {}

/** Check capability without touching jsdom's unimplemented canvas.getContext. */
export function createRenderer(canvas: HTMLCanvasElement): THREE.WebGLRenderer {
  if (typeof WebGL2RenderingContext === "undefined") {
    throw new WebGLUnavailable("WebGL2 unavailable; preserving 2D stage");
  }
  const options = { antialias: true, alpha: false, preserveDrawingBuffer: true };
  const context = canvas.getContext("webgl2", options);
  if (!(context instanceof WebGL2RenderingContext)) {
    throw new WebGLUnavailable("WebGL2 context unavailable");
  }
  return new THREE.WebGLRenderer({ canvas, context, ...options });
}

/** Resource owners release on unmount; primitives are disposed by their rig owners. */
export function mountStudio(
  canvas: HTMLCanvasElement, rigs: readonly CharacterRig[],
  seats: readonly Immutable<SeatPresentation>[], ready: (frame: FrameSubmitter) => void,
): () => void {
  const renderer = createRenderer(canvas);
  const root = createRoot(canvas);
  const release = () => {
    root.unmount(); renderer.dispose(); renderer.forceContextLoss();
  };
  try {
    root.configure({ gl: renderer, frameloop: "never", dpr: 1,
      size: { width: 1920, height: 1080, top: 0, left: 0 },
      camera: { fov: 42, near: 0.1, far: 100 }, });
    root.render(<Studio rigs={rigs} seats={seats} ready={ready} />);
  } catch (error: unknown) { release(); throw error; }
  return release;
}
