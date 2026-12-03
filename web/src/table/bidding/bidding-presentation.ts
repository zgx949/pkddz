/** Fixed presentation vocabulary and deterministic selectors, never bid decisions. */
import type { SeatIndex, ShowmatchAction } from "../../shared/types";
import type { CharacterState } from "../../timeline/state";
import type { BidStageState } from "../../timeline/showmatch-state";
import type { SceneFrame } from "../../stage/render/frame";
export const BID_WORDS: Readonly<Record<ShowmatchAction, string>> = Object.freeze({
  call: "叫地主", no_call: "不叫", rob: "抢地主", no_rob: "不抢",
});
export function bidHeading(state: BidStageState): string {
  const view = state.overlay;
  if (view.status === "STOPPED") return "本场已停止";
  if (view.landlord_physical_seat !== null) return "地主已锁定";
  if (view.status === "CREATED") return "等待发牌";
  if (state.dealProgress < 1) return "发牌";
  if (view.phase === "reclaim") return "叫牌者抢回";
  if (view.phase === "rob") return "抢地主";
  if (view.phase === null) return "本副无人叫地主，重新发牌";
  return "叫地主";
}
export function bidRole(state: BidStageState, seat: SeatIndex): string {
  const overlay = state.overlay;
  if (overlay.landlord_physical_seat === seat) return "地主";
  if (overlay.landlord_physical_seat !== null) return "农民";
  if (overlay.candidate_seat === seat) return "候选地主";
  return "待定";
}
function character(state: BidStageState, seat: SeatIndex): CharacterState {
  const action = state.actions.find((item) => item.clip.payload.physical_seat === seat);
  let anim: CharacterState["anim"] = "idle";
  if (state.overlay.actor_seat === seat && state.overlay.status === "ACTIVE")
    anim = "think";
  if (action) {
    anim = "idle";
    if (["call", "rob"].includes(action.clip.payload.action)) anim = "smug";
  }
  return { seat, anim, progress: action?.progress ?? 0,
    elapsedMs: action?.elapsedMs ?? 0, clip: null, mouthOpen: 0,
    active: anim !== "idle", held: false };
}
export function bidScene(state: BidStageState): SceneFrame {
  return { timeMs: state.timeMs, landlordSeat: state.overlay.landlord_physical_seat,
    characters: [character(state, 0), character(state, 1), character(state, 2)],
    camera: { preset: "wide", previousPreset: "wide", transitionProgress: 1,
      clip: null, elapsedMs: 0, active: false }, effects: [] };
}
