/** A single 1920 × 1080 presentation for both modes, fed only evaluated snapshots. */
import { useEffect, type ReactNode } from "react";
import type { SeatIndex, SeatPresentation } from "../../shared/types";
import type { Immutable, StageState } from "../../timeline/state";
import type { BidStageState } from "../../timeline/showmatch-state";
import { CHIBI_ASSETS, chibiFor } from "../../stage/scene/chibi-assets";
import { StageOverlay } from "../../stage/overlay/StageOverlay";
import { BiddingOverlay } from "../../stage/overlay/BiddingOverlay";
import { CardBacks } from "../../stage/overlay/Cards";
import { DramaOverlay } from "../../stage/overlay/drama";
import type { HudFacts } from "../../stage/overlay/hud-facts";
import "../../stage/stage.css";
import { HappySetupButton } from "./HappyLayout";
import { ROSTER } from "../roster";
import type { SeatKind } from "../types";
import { LiftContext, useSpectator, visualSeat, type LiftSelection } from "../../stage/overlay/spectator";

export function HappyTable({ state, bid, seats, duration, time, playing, hud,
  mode, idleNames, selection = null, dramaTime = time, skipSelection }: {
  state?: StageState | null; bid?: BidStageState | null;
  seats?: Immutable<readonly SeatPresentation[]>; duration: number; time: number;
  playing: boolean; hud?: HudFacts | null; mode: "happy" | "classic";
  idleNames: readonly string[];
  selection?: LiftSelection | null; dramaTime?: number;
  skipSelection?: () => void;
}) {
  const { perspectiveSeat, choose, godMode } = useSpectator();
  const position = (seat: number) => visualSeat(seat as SeatIndex, perspectiveSeat);
  const visibleLift = selection && (godMode || selection.seat === perspectiveSeat) ? selection : null;
  useEffect(() => {
    if (playing && selection && !godMode && selection.seat !== perspectiveSeat) skipSelection?.();
  }, [playing, selection, godMode, perspectiveSeat, skipSelection]);
  const roster = seats ?? idleNames.map((name, seat) => ({ seat, display_name: Object.hasOwn(ROSTER, name) ? name === "greedy_bot" ? "贪心 Bot" : name === "random_bot" ? "随机 Bot" : ROSTER[name as SeatKind] : name,
    agent_id: name, character: name, voice: "" } as SeatPresentation));
  const landlord = bid?.overlay.landlord_physical_seat ?? state?.overlay.landlord_seat;
  const actor = bid?.overlay.actor_seat ?? state?.overlay.seat;
  let overlay: ReactNode = <>
    <section className="hud-bottom happy-idle-bottom" aria-label="底牌"><CardBacks /></section>
    <div className="happy-invite"><small>三位选手 · 一桌好戏</small>
      <h1>{mode === "happy" ? "欢乐叫抢地主" : "经典斗地主擂台"}</h1>
      <p>尚未开局 · 选好三位选手，开始新一局。</p>
      <HappySetupButton /></div>
  </>;
  if (bid) overlay = <BiddingOverlay state={bid} durationMs={duration} />;
  else if (state && seats) overlay = <StageOverlay state={state} seats={seats}
    durationMs={duration} playing={playing} hud={hud} happy />;
  return <LiftContext.Provider value={visibleLift}><div className="happy-table" aria-label={mode === "happy" ? "叫抢地主牌桌" : "对局牌桌"}
    data-perspective={perspectiveSeat} data-god-mode={godMode} data-lift-seat={visibleLift?.seat}
    data-segment={bid ? "bid" : state ? "play" : "empty"}>
    <svg viewBox="0 0 1920 1080" preserveAspectRatio="none" role="presentation">
      <foreignObject width="1920" height="1080"><section className="happy-canvas" id="happy-table-canvas">
        {roster.map((seat) => <button type="button" className={`happy-portrait happy-portrait-${position(seat.seat)}`}
          key={seat.seat} data-seat={seat.seat} data-active={actor === seat.seat}
          onClick={() => choose(seat.seat as SeatIndex)}
          aria-label={`切换至 ${seat.display_name} 视角`} aria-pressed={perspectiveSeat === seat.seat}
          title={`切换至 ${seat.display_name} 视角`}>
          <img src={CHIBI_ASSETS[chibiFor(seat) ?? "bot"].url} alt={`${seat.display_name} Q版立绘`} />
          {landlord === seat.seat && <span className="happy-crown" aria-label="地主皇冠">♛</span>}
          {!state && !bid && <div className="happy-idle-name">{["下方席", "左方席", "右方席"][position(seat.seat)]} · {seat.display_name}<small>积分 0</small></div>}
        </button>)}
        {overlay}
        {state && <div className="happy-move-lanes" aria-label="三席出牌落区">
          {[0, 1, 2].map((seat) => <div key={seat} data-seat={seat} className={`happy-move-lane happy-move-lane-${position(seat)}`}
            data-occupied={state.overlay.last_move?.seat === seat}>{["下方席出牌", "左方席出牌", "右方席出牌"][position(seat)]}</div>)}
        </div>}
        {bid && <div className="happy-bid-display" aria-label="观战叫抢状态">
          <span className="happy-bid-pill" data-active={bid.recent.at(-1)?.clip.payload.action === "call" || bid.recent.at(-1)?.clip.payload.action === "rob"}>
            {bid.overlay.phase === "call" ? "叫地主" : "抢地主"}</span>
          <span className="happy-alarm" aria-label="选手思考中，无固定倒计时"><i>◷</i><small>思考中</small></span>
          <span className="happy-bid-pill" data-active={bid.recent.at(-1)?.clip.payload.action.startsWith("no_")}>{bid.overlay.phase === "call" ? "不叫" : "不抢"}</span>
          <p>{actor != null ? `${roster[actor]?.display_name} · 等待选手行动` : "本轮叫抢已结束"}</p>
        </div>}
        {(bid || state) && <DramaOverlay time={dramaTime} thinkingSeat={bid ? actor :
          state?.characters.find((seat) => seat.active && seat.anim === "think")?.seat ?? null} />}
        <p className="happy-table-engraving">{mode === "happy" ? "欢乐叫抢场 · 正式分 ±2/±1" : "经典擂台场 · 三席明牌观战"}</p>
      </section></foreignObject>
    </svg>
  </div></LiftContext.Provider>;
}
