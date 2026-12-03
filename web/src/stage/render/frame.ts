/** Minimal display frame; old callers keep their exact landlord behavior. */
import type { SeatIndex } from "../../shared/types";
import type { StageState } from "../../timeline/state";
export type SceneFrame = Pick<StageState,
  "timeMs" | "characters" | "camera" | "effects"> & {
    readonly landlordSeat: SeatIndex | null;
  };
export function sceneFrame(state: StageState | SceneFrame): SceneFrame {
  if ("landlordSeat" in state) return state;
  return { timeMs: state.timeMs, characters: state.characters, camera: state.camera,
    effects: state.effects, landlordSeat: state.overlay.landlord_seat };
}
