/** FR-STG-05: five camera poses and history-free transition interpolation. */
import { PerspectiveCamera, Vector3 } from "three";
import type { CameraPreset } from "../../shared/types";
import type { CameraState } from "../../timeline/state";

interface CameraPose {
  position: [number, number, number];
  target: [number, number, number];
}
export const CAMERA_POSES: Readonly<Record<CameraPreset, CameraPose>> = {
  wide: { position: [0, 5.1, 17], target: [0, 1.85, 0] },
  top: { position: [0, 11.8, 20], target: [0, 1.5, 0] },
  closeup_0: { position: [-3.1, 5.1, 16.1], target: [-3.9, 2.15, 0.6] },
  closeup_1: { position: [1.7, 5.1, 14.7], target: [0.9, 2.15, -0.8] },
  closeup_2: { position: [-0.1, 5.1, 14.7], target: [-0.9, 2.15, -0.8] },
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
