/** A 1920×1080 letterboxed show canvas, reusing the stage's scene and overlay. */
import { SceneBackground } from "../../stage/render/SceneBackground";
import { StageOverlay } from "../overlay/StageOverlay";
import type { HudFacts } from "../overlay/hud-facts";
import "../../stage/stage.css";
import type { ArenaPlaybackState } from "../../arena/view/playback";
import { SEAT_NAMES } from "../../arena/session/types";
import { DramaOverlay } from "../drama/drama";
import "./table.css";

const modes = { live: "直播画面", replay: "本局回放" };

function EmptySeats() {
  return (
    <div className="arena-empty-seats">
      {SEAT_NAMES.map((name) => (
        <section key={name} aria-label={`${name}尚未发牌`}>
          <span>{name}</span>
          <strong>尚未发牌</strong>
          <small>等待开始</small>
        </section>
      ))}
    </div>
  );
}
function EmptyTable({ note }: { note?: string }) {
  return (
    <div className="arena-table-empty">
      <div className="arena-table-shape" aria-hidden="true">
        <span>♠</span>
      </div>
      <div className="arena-table-invite">
        <p>三位选手，一桌好戏</p>
        <h2>尚未开局</h2>
        <p>{note ?? "点击右侧「开始新一局」"}</p>
      </div>
      <EmptySeats />
    </div>
  );
}
export function ArenaTable({
  view,
  emptyNote,
  hud,
}: {
  view: ArenaPlaybackState;
  emptyNote?: string;
  hud?: HudFacts | null;
}) {
  const { timeline, state } = view;
  return (
    <div className="arena-table" aria-label="对局牌桌" data-mode={view.mode}>
      <SceneBackground
        state={state}
        seats={timeline?.seats}
        cameraOverride={view.camera}
      />
      <svg
        className="stage-surface"
        viewBox="0 0 1920 1080"
        preserveAspectRatio="xMidYMid meet"
        role="presentation"
      >
        <foreignObject width="1920" height="1080">
          <section className="stage-canvas" aria-label="1920 × 1080 对局画布">
            <div className="arena-table-brand">
              PKDDZ <span>斗地主擂台</span>
            </div>
            <ShowOverlay view={view} emptyNote={emptyNote} hud={hud} />
            {state && <DramaOverlay time={view.time} thinkingSeat={
              state.characters.find((seat) => seat.active && seat.anim === "think")?.seat
              ?? null} />}
            <p className="arena-table-note">
              {modes[view.mode]}
              <span>三席手牌 · 动作 · 字幕 · 比分</span>
            </p>
          </section>
        </foreignObject>
      </svg>
    </div>
  );
}

function ShowOverlay({
  view,
  emptyNote,
  hud,
}: {
  view: ArenaPlaybackState;
  emptyNote?: string;
  hud?: HudFacts | null;
}) {
  if (!view.state || !view.timeline) return <EmptyTable note={emptyNote} />;
  return (
    <StageOverlay
      state={view.state}
      seats={view.timeline.seats}
      durationMs={view.timeline.duration_ms}
      playing={view.playing}
      hud={hud}
    />
  );
}
