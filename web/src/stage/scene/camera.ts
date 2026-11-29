/** FR-STG-05: five camera poses and history-free transition interpolation. */
import { PerspectiveCamera, Vector3 } from "three";
import type { CameraPreset } from "../../shared/types";
import type { CameraState } from "../../timeline/state";

interface CameraPose {
  position: [number, number, number];
  target: [number, number, number];
}
export const CAMERA_POSES: Readonly<Record<CameraPreset, CameraPose>> = {
  wide: { position: [0, 5.1, 10.8], target: [0, 1.4, 0] },
  top: { position: [0, 11.8, 0.01], target: [0, 0.9, 0] },
  closeup_0: { position: [-4.5, 3.3, 5.5], target: [-2.25, 2.0, 0.1] },
  closeup_1: { position: [0, 3.4, 4.5], target: [0, 2.1, -1.45] },
  closeup_2: { position: [4.5, 3.3, 5.5], target: [2.25, 2.0, 0.1] },
};

/** The override uses the existing sync command without creating another evaluator. */
export function applyCamera(
  camera: PerspectiveCamera, state: CameraState, override: CameraPreset | null,
): void {
  let preset = state.preset;
  let progress = state.transitionProgress;
  if (override !== null) { preset = override; progress = 1; }
  const previous = CAMERA_POSES[state.previousPreset];
  const current = CAMERA_POSES[preset];
  const blend = progress * progress * (3 - 2 * progress);
  camera.position.fromArray(previous.position)
    .lerp(new Vector3(...current.position), blend);
  const target = new Vector3(...previous.target)
    .lerp(new Vector3(...current.target), blend);
  if (progress === 1) {
    camera.position.fromArray(current.position); target.fromArray(current.target);
  }
  camera.lookAt(target);
  camera.updateMatrixWorld(true);
}
