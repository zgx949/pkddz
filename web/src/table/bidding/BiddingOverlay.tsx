/** Pure selected-snapshot bidding overlay, sharing the frozen HUD geometry. */
import type { BidStageState } from "../../timeline/showmatch-state";
import { BidAction } from "./BidAction";
import { BidSeat } from "./BidSeat";
import { BidTop } from "./BidTop";
import { bidHeading } from "./bidding-presentation";
import { formatTime } from "../overlay/StageOverlay";
import "./bidding.css";
export function BiddingOverlay({ state, durationMs }: {
  state: BidStageState; durationMs: number;
}) {
  return <div className="stage-overlay stage-hud bidding-overlay">
    <div className="hud-time" aria-label="演出时间"><span>叫抢地主</span>
      <time>{formatTime(state.timeMs)} <small>/ {formatTime(durationMs)}</small></time>
    </div>
    <BidTop state={state} />
    <div className="hud-round"><p>第 {state.overlay.deal_attempt + 1} 副</p>
      <h1>{bidHeading(state)}</h1><small>等待选手行动</small></div>
    {state.seats.map((presentation) => <BidSeat key={presentation.seat}
      state={state} seat={presentation.seat} presentation={presentation} />)}
    <BidAction state={state} />
  </div>;
}
