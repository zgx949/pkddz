/** Pure spectator HUD: all facts and every motion come from explicit inputs. */
import type { OverlayPayload, SeatIndex, SeatPresentation } from "../../shared/types";
import type { Immutable, StageState } from "../../timeline/state";
import { HudTop } from "./HudTop";
import { MoveDisplay } from "../cards/MoveDisplay";
import { SeatPanel } from "./SeatPanel";
import { Settlement } from "./Settlement";
import type { HudFacts } from "./hud-facts";
import "../frame/overlay.css";
export { readHand } from "../cards/card-model";
export type { HudFacts } from "./hud-facts";
const statuses: Record<OverlayPayload["status"], string> = {
  CREATED: "等待发牌", DEALT: "已发牌", PLAYING: "对局进行中",
  SUSPENDED: "对局已挂起", FINISHED: "正式终局", FORFEITED: "判负终局",
};
export function formatTime(time: number): string {
  const milliseconds = Math.floor(Math.max(0, time));
  const minutes = Math.floor(milliseconds / 60000).toString().padStart(2, "0");
  const seconds = (Math.floor(milliseconds / 1000) % 60).toString().padStart(2, "0");
  return `${minutes}:${seconds}.${(milliseconds % 1000).toString().padStart(3, "0")}`;
}
export interface StageOverlayProps {
  state: StageState;
  seats: Immutable<readonly SeatPresentation[]>;
  durationMs: number;
  playing: boolean;
  hud?: HudFacts | null;
  happy?: boolean;
}
function Round({ state, name }: {
  state: StageState; name: (seat: SeatIndex) => string;
}) {
  const overlay = state.overlay;
  let heading = "等待行动";
  let acting = "无活动行动座位";
  if (overlay.turn_id !== null) heading = `第 ${overlay.turn_id} 回合`;
  if (["FINISHED", "FORFEITED"].includes(overlay.status)) heading = "本局结束";
  if (overlay.seat !== null) acting = `${name(overlay.seat)} · 当前行动`;
  if (overlay.seat !== null && overlay.status === "SUSPENDED") {
    acting = `${name(overlay.seat)} · 行动挂起`;
  }
  return <div className="hud-round"><p>{statuses[overlay.status]}</p>
    <h1>{heading}</h1><small>{acting}</small></div>;
}
function OverlayContent({ state, seats, hud, happy }: StageOverlayProps) {
  function name(seat: SeatIndex): string {
    return seats.find((item) => item.seat === seat)?.display_name || `座位 ${seat}`;
  }
  return <>
    <HudTop state={state} hud={hud} /><Round state={state} name={name} />
    <MoveDisplay state={state} hud={hud} name={name} happy={happy} />
    {seats.map((presentation) => <SeatPanel key={presentation.seat}
      seat={presentation.seat} presentation={presentation} state={state} hud={hud} />)}
    <div className="stage-subtitles hud-subtitles" aria-label="字幕">
      {state.subtitles.map(({ clip }) => <p key={clip.id}>
        <span>{name(clip.payload.seat)}</span>{clip.payload.text}
      </p>)}
    </div>
    <Settlement state={state} seats={seats} />
  </>;
}
export function StageOverlay(props: StageOverlayProps) {
  let playback = "暂停";
  if (props.playing) playback = "播放";
  return <div className="stage-overlay stage-hud">
    <div className="hud-time" aria-label="演出时间">
      <span>演出时间 · {playback}</span>
      <time>{formatTime(props.state.timeMs)} <small>
        / {formatTime(props.durationMs)}</small></time>
    </div>
    <OverlayContent {...props} />
  </div>;
}
