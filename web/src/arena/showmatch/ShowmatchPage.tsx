/** Explicit mode entry; legacy /, /stage and /director keep their existing owners. */
import { ShowmatchStageView } from "./ShowmatchStageView";
import { HappyTable } from "../happy/HappyTable";
import { HappyLayout } from "../happy/HappyLayout";
import { showmatchHud } from "./hud";
import { ShowmatchControls } from "./ShowmatchControls";
import { ShowmatchTransport } from "./ShowmatchTransport";
import { ShowmatchInfo } from "./ShowmatchInfo";
import { useShowmatch, useShowmatchPlayback } from "./use-showmatch";
import { showmatchAudioAllowed, useShowmatchAudio } from "./use-showmatch-audio";
import type { ShowmatchApi } from "./api";
import { DramaProvider } from "../../stage/overlay/drama";
import "../arena.css";
import "../transport.css";
import "./showmatch.css";
import { useState } from "react";
import type { ShowmatchPlayers } from "../../shared/types";
import { ROSTER } from "../roster";
function ShowmatchHome({ api }: { api?: ShowmatchApi }) {
  const [players, setPlayers] = useState<ShowmatchPlayers>(["greedy_bot", "greedy_bot", "random_bot"]);
  const { snapshot, controller } = useShowmatch(api);
  const connected = snapshot.connection === "ready" && !snapshot.error;
  const { view, playback } = useShowmatchPlayback(snapshot.live?.timeline ?? null,
    { createdGame: controller.createdGameId,
      connected: connected && snapshot.live?.status !== "paused" });
  const audio = useShowmatchAudio(view,
    showmatchAudioAllowed(connected, snapshot.live?.status, view));
  const state = view.state;
  const play = state?.kind === "play" ? state : null;
  const bid = state?.kind === "bid" ? state : null;
  return <DramaProvider live={snapshot.live}>
    <HappyLayout mode="happy" game={snapshot.game} connected={connected} audio={audio}
      active={["running", "paused", "error"].includes(snapshot.live?.status ?? snapshot.service?.active?.status ?? "idle")}
      limited={snapshot.config?.budget_limit_enabled !== false}
      multiplier={bid?.overlay.bid_multiplier ?? play?.bid.bid_multiplier ?? 1}
      score={String(play?.state.overlay.scores[0] ?? 0)}
      lineup={snapshot.live?.roster.map((seat) => seat.display_name).join(" / ") ?? players.map((kind) => ROSTER[kind]).join(" / ")}
      attention={Boolean(snapshot.error || snapshot.controlError || snapshot.config?.spending_blocked)}
      settings={<>
        <ShowmatchControls snapshot={snapshot} controller={controller} players={players} change={setPlayers} />
        <ShowmatchInfo snapshot={snapshot} controller={controller} />
        <ShowmatchTransport view={view} playback={playback} audio={audio} hideAudio />
        {snapshot.game !== snapshot.service?.active?.game_id && snapshot.service?.active
          && <button onClick={controller.watch}>观看当前服务对局</button>}
      </>}>
      <HappyTable mode="happy" state={play ? { ...play.state, timeMs: play.timeMs } : null}
        bid={bid} seats={state?.seats} duration={view.timeline?.duration_ms ?? 0}
        time={view.time} playing={view.playing} hud={play ? showmatchHud(play) : null}
        idleNames={players} />
    </HappyLayout>
  </DramaProvider>;
}
export function ShowmatchPage({ api }: { api?: ShowmatchApi }) {
  if (new URLSearchParams(location.search).get("arena") === "stage")
    return <ShowmatchStageView search={location.search} api={api} />;
  return <ShowmatchHome api={api} />;
}
