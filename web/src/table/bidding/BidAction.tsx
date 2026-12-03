/** Bubble history and transient subtitle are driven only by bid.action clips. */
import type { BidStageState } from "../../timeline/showmatch-state";
import { BID_WORDS } from "./bidding-presentation";
import { useSpectator, visualSeat } from "../frame/spectator";
export function BidAction({ state }: { state: BidStageState }) {
  const { perspectiveSeat } = useSpectator();
  const action = state.actions.at(-1);
  let subtitle = null;
  if (action) {
    const seat = action.clip.payload.physical_seat;
    subtitle = <p><span>{state.seats[seat]?.display_name}</span>
      {BID_WORDS[action.clip.payload.action]}</p>;
  }
  if (!action && state.overlay.landlord_physical_seat !== null) {
    const seat = state.overlay.landlord_physical_seat;
    subtitle = <p><span>{state.seats[seat]?.display_name}</span>成为地主</p>;
  }
  return <>
    {state.recent.map((item) => <div key={item.key}
      className={`bid-bubble bid-bubble-${visualSeat(item.clip.payload.physical_seat, perspectiveSeat)}`}
      data-seat={item.clip.payload.physical_seat}
      data-active={state.actions.some((current) => current.key === item.key)}
      data-source={item.clip.source.seq} data-attempt={item.attempt}>
      {BID_WORDS[item.clip.payload.action]}
    </div>)}
    <div className="stage-subtitles hud-subtitles bid-subtitles" aria-label="字幕">
      {subtitle}
    </div>
  </>;
}
