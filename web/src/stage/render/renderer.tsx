/** The only WebGL boundary: fixed 1920×1080, R3F never-loop, explicit submit only. */
import { createRoot, extend } from "@react-three/fiber";
import * as THREE from "three";
import type { SeatPresentation } from "../../shared/types";
import type { Immutable } from "../../timeline/state";
import type { CharacterRig } from "../characters/placeholder";
import { Studio, type FrameSubmitter } from "./Studio";
import { createSceneAssets, type SceneAssets } from "./scene-assets";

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
  onError: (error: unknown) => void = console.error,
): () => void {
  const renderer = createRenderer(canvas);
  let root: ReturnType<typeof createRoot> | undefined;
  let assets: SceneAssets | undefined;
  let disposed = false;
  const release = () => {
    if (disposed) return;
    disposed = true;
    try { root?.unmount(); }
    finally { assets?.dispose(); renderer.dispose(); renderer.forceContextLoss(); }
  };
  try {
    root = createRoot(canvas);
    // Allocation errors stay synchronous, before R3F starts its independent commit.
    assets = createSceneAssets(rigs);
    root.configure({ gl: renderer, frameloop: "never", dpr: 1,
      size: { width: 1920, height: 1080, top: 0, left: 0 },
      camera: { fov: 42, near: 0.1, far: 100 }, });
    root.render(<Studio rigs={rigs} seats={seats} ready={ready}
      assets={assets} onError={onError} />);
  } catch (error: unknown) { release(); throw error; }
  return release;
}
