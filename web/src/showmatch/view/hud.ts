/** Selected snapshots alone reveal bottom ranks; live metadata never leaks back. */
import type { ShowmatchState } from "../../timeline/showmatch-state";
import type { HudFacts } from "../../table/overlay/hud-facts";
export function showmatchHud(state: ShowmatchState | null): HudFacts {
  let bottomText: string | null = null;
  if (state?.kind === "play") bottomText = state.bid.bottom_cards;
  return { bottomText, turnTimer: null, modeLabel: "欢乐叫抢 · 正式分 ±2/±1" };
}
