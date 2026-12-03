/** Familiar three-seat placement, keeping every spectator hand visible. */
import type { AnimName, SeatIndex, SeatPresentation } from "../../shared/types";
import type { Immutable, StageState } from "../../timeline/state";
import { Cards } from "../cards/Cards";
import type { HudFacts } from "./hud-facts";
import { TurnClock } from "./TurnClock";
import { useContext } from "react";
import { LiftContext, useSeatView, useSpectator } from "../frame/spectator";
const actions: Record<AnimName, string> = {
  idle: "待机", think: "思考", play_card: "出牌", smug: "得意",
  shocked: "震惊", win: "胜利动作", lose: "失败动作",
};
export function scoreText(score: number): string {
  if (score > 0) return `+${score}`;
  return String(score);
}
function SeatHeading({ seat, presentation, state }: {
  seat: SeatIndex; presentation: Immutable<SeatPresentation>; state: StageState;
}) {
  const { choose, interactive } = useSpectator();
  let roleClass = "stage-role";
  let role = "农民";
  if (state.overlay.landlord_seat === seat) {
    roleClass += " is-landlord";
    role = "地主";
  }
  return <header className="hud-seat-heading">
    <span className={roleClass}>{role}</span>
    <h2 title={presentation.display_name}>
      {interactive ? <button type="button" className="happy-seat-switch" onClick={() => choose(seat)}
        aria-label={`切换至 ${presentation.display_name} 视角`}>
        {presentation.display_name || `座位 ${seat}`}</button> : presentation.display_name || `座位 ${seat}`}</h2>
    <span className="hud-remaining" data-alert={state.overlay.cards_left[String(seat) as "0" | "1" | "2"] <= 2}>剩余 <strong>
      {state.overlay.cards_left[String(seat) as "0" | "1" | "2"]}
    </strong> 张</span>
  </header>;
}
function dealSpread(state: StageState): number {
  if (state.overlay.status !== "DEALT") return 1;
  const eventSeq = state.camera.clip?.event_seq;
  // A visible Dealt interval can be supplied by its existing after-event pause.
  const interval = state.pauses.find(({ clip }) => clip.event_seq === eventSeq
    && clip.id.endsWith(":pause:after"));
  if (interval) return interval.progress;
  return 1;
}
export function SeatPanel({ seat, presentation, state, hud }: {
  seat: SeatIndex; presentation: Immutable<SeatPresentation>; state: StageState;
  hud?: HudFacts | null;
}) {
  const key = String(seat) as "0" | "1" | "2";
  const { position, hidden } = useSeatView(seat);
  const lift = useContext(LiftContext);
  const active = state.overlay.seat === seat;
  let empty = "空手";
  let action = "";
  if (state.overlay.status === "CREATED") empty = "尚未发牌";
  if (active) action = "当前行动";
  if (active && state.overlay.status === "SUSPENDED") action = "行动已挂起";
  let timer = null;
  if (hud?.turnTimer?.seat === seat) timer = hud.turnTimer;
  return <section className={`stage-seat hud-seat hud-seat-${position}`} data-seat={seat}
    data-active={active} data-deal-progress={dealSpread(state)}
    aria-label={`座位 ${seat} ${presentation.display_name}`}>
    <SeatHeading seat={seat} presentation={presentation} state={state} />
    <Cards text={state.overlay.hands[key]} ids={hud?.cardIdsBySeat?.[key]}
      empty={empty} spread={dealSpread(state)} hidden={hidden}
      selection={lift?.seat === seat && !hidden ? lift : null} />
    <footer className="hud-seat-footer">
      <span data-action={state.characters[seat].anim}>
        {actions[state.characters[seat].anim]}<small>{action}</small>
      </span>
      <span className="stage-score hud-score">正式分 <strong>
        {scoreText(state.overlay.scores[seat])}</strong></span>
    </footer>
    {active && <TurnClock timer={timer} />}
  </section>;
}
