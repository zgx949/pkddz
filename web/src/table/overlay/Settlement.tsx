/** The battle report displays the supplied formal result without recomputing it. */
import type { SeatPresentation } from "../../shared/types";
import type { Immutable, StageState } from "../../timeline/state";
import { scoreText } from "./SeatPanel";
export function Settlement({ state, seats }: {
  state: StageState; seats: Immutable<readonly SeatPresentation[]>;
}) {
  const overlay = state.overlay;
  if (overlay.status !== "FINISHED" && overlay.status !== "FORFEITED") return null;
  let winner = "农民胜利";
  if (overlay.scores[overlay.landlord_seat] > 0) winner = "地主胜利";
  let reason = "全部出完 · 本局战报";
  if (state.effects.some(({ clip }) => clip.payload.fx === "spring")) {
    reason = "全部出完 · 春天 · 本局战报";
  }
  if (overlay.status === "FORFEITED") reason = "判负终局 · 本局战报";
  return <section className="hud-settlement" aria-label="本局战报">
    <p>{reason}</p><h2>{winner}</h2>
    <div>{seats.map((seat) => <p key={seat.seat}>
      <span>{seat.display_name || `座位 ${seat.seat}`}</span>
      <strong>{scoreText(overlay.scores[seat.seat])} 分</strong>
    </p>)}</div>
    <small>正式赛固定积分 · 动效不改变结算</small>
  </section>;
}
