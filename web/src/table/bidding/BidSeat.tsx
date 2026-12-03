/** Physical-seat hand, role and honest unknown action clock. */
import type { SeatIndex, SeatPresentation } from "../../shared/types";
import type { Immutable } from "../../timeline/state";
import type { BidStageState } from "../../timeline/showmatch-state";
import { bidRole } from "./bidding-presentation";
import { Cards } from "../cards/Cards";
import { TurnClock } from "../overlay/TurnClock";
import { useSeatView, useSpectator } from "../frame/spectator";
export function BidSeat({ state, seat, presentation }: {
  state: BidStageState; seat: SeatIndex; presentation: Immutable<SeatPresentation>;
}) {
  const { position, hidden } = useSeatView(seat);
  const { choose, interactive } = useSpectator();
  const active = state.overlay.actor_seat === seat
    && state.overlay.status === "ACTIVE";
  const role = bidRole(state, seat);
  let roleClass = "stage-role";
  if (role === "地主") roleClass += " is-landlord";
  let note = "等待选手行动";
  if (state.overlay.status === "STOPPED") note = "本场已停止";
  return <section className={`stage-seat hud-seat hud-seat-${position}`} data-seat={seat}
    data-active={active} data-deal-progress={state.dealProgress}
    aria-label={`物理席 ${seat} ${presentation.display_name}`}>
    <header className="hud-seat-heading">
      <span className={roleClass}>{role}</span>
      <h2 title={presentation.display_name}>{interactive ? <button type="button" className="happy-seat-switch"
        onClick={() => choose(seat)} aria-label={`切换至 ${presentation.display_name} 视角`}>
        {presentation.display_name}</button> : presentation.display_name}</h2>
      <span className="hud-remaining" data-alert={state.overlay.cards_left[seat] <= 2}>剩余 <strong>
        {state.overlay.cards_left[seat]}</strong> 张</span>
    </header>
    <Cards text={state.overlay.hands[seat]} spread={state.dealProgress} hidden={hidden}
      empty="尚未发牌" />
    <footer className="hud-seat-footer"><span>{note}</span>
      <span className="hud-score">正式分 <strong>0</strong></span></footer>
    {active && <TurnClock timer={null} />}
  </section>;
}
