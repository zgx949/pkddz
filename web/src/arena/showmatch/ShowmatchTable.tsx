/** Stable physical cast and the real scene/HUD inside the original letterbox. */
import { SceneBackground } from "../../stage/scene/SceneBackground";
import { StageOverlay } from "../../stage/overlay/StageOverlay";
import { BiddingOverlay } from "../../stage/overlay/BiddingOverlay";
import { BidMultiplier } from "../../stage/overlay/BidTop";
import { bidScene } from "../../stage/overlay/bidding-presentation";
import { showmatchHud } from "./hud";
import { DramaOverlay } from "../../stage/overlay/drama";
import type { ShowmatchPlaybackState } from "./playback";
import "../../stage/stage.css";
import "../table.css";
function Content({ view }: { view: ShowmatchPlaybackState }) {
  const state = view.state;
  if (!state) return <div className="showmatch-empty"><h2>叫抢地主</h2>
    <p>选好三位选手，开始新一局。</p><span>下方席 · 左方席 · 右方席</span></div>;
  if (state.kind === "bid") return <BiddingOverlay state={state}
    durationMs={view.timeline?.duration_ms ?? 0} />;
  return <>
    <StageOverlay state={{ ...state.state, timeMs: state.timeMs }} seats={state.seats}
      playing={view.playing} durationMs={view.timeline?.duration_ms ?? 0}
      hud={showmatchHud(state)} />
    <div className="stage-overlay stage-hud"><BidMultiplier
      multiplier={state.bid.bid_multiplier} /></div>
  </>;
}
export function ShowmatchTable({ view }: { view: ShowmatchPlaybackState }) {
  let scene = null;
  const state = view.state;
  if (state?.kind === "bid") scene = bidScene(state);
  if (state?.kind === "play") scene = state.state;
  return <div className="arena-table showmatch-table" aria-label="叫抢地主牌桌"
    data-segment={state?.kind ?? "empty"} data-time={view.time}>
    <SceneBackground state={scene} seats={state?.seats} cameraOverride={view.camera} />
    <svg className="stage-surface" viewBox="0 0 1920 1080"
      preserveAspectRatio="xMidYMid meet" role="presentation">
      <foreignObject width="1920" height="1080">
        <section className="stage-canvas" aria-label="1920 × 1080 叫抢画布">
          <div className="arena-table-brand">PKDDZ <span>欢乐叫抢</span></div>
          <Content view={view} />
          {state && <DramaOverlay time={view.time} thinkingSeat={
            state.kind === "bid" ? state.overlay.actor_seat
              : state.state.characters.find((seat) => seat.active
                && seat.anim === "think")?.seat ?? null} />}
          <p className="arena-table-note">叫抢地主<span>三席固定 · 正式分 ±2/±1</span></p>
        </section>
      </foreignObject>
    </svg>
  </div>;
}
