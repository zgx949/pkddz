/** Explicit mode entry; legacy /, /stage and /director keep their existing owners. */
import { ShowmatchStageView } from "./ShowmatchStageView";
import { HappyTable } from "../table/happy/HappyTable";
import { HappyLayout } from "../table/happy/HappyLayout";
import { showmatchHud } from "../showmatch/view/hud";
import { ShowmatchControls } from "../controls/showmatch/ShowmatchControls";
import { ShowmatchTransport } from "../controls/showmatch/ShowmatchTransport";
import { ShowmatchInfo } from "../controls/showmatch/ShowmatchInfo";
import { useShowmatch, useShowmatchPlayback } from "../showmatch/session/use-showmatch";
import { showmatchAudioAllowed, useShowmatchAudio } from "../showmatch/view/use-showmatch-audio";
import type { ShowmatchApi } from "../api/showmatch/api";
import { DramaProvider } from "../table/drama/drama";
import "../controls/arena/arena.css";
import "../controls/arena/transport.css";
import "../controls/showmatch/showmatch.css";
import { useMemo, useState } from "react";
import { happyShowmatch, liftAt, sourceTime } from "../table/happy/timing";
import type { ShowmatchPlayers } from "../shared/types";
import { ROSTER } from "../controls/settings/roster";
import { ProviderCatalog, useModelLabel } from "../controls/settings/ProviderSettings";
function ShowmatchHome({ api }: { api?: ShowmatchApi }) {
  const modelLabel = useModelLabel();
  const [players, setPlayers] = useState<ShowmatchPlayers>(["greedy_bot", "greedy_bot", "random_bot"]);
  const { snapshot, controller } = useShowmatch(api);
  const connected = snapshot.connection === "ready" && !snapshot.error;
  const serviceStatus = snapshot.live?.status ?? snapshot.service?.active?.status;
  const gameFault = snapshot.live?.error
    || (serviceStatus === "error" ? "对局异常中断，请查看调用日志。" : "");
  // The showmatch controller also mirrors live.error into snapshot.error.
  const requestFault = snapshot.controlError || (snapshot.connection !== "ready"
    || snapshot.uncertain || snapshot.error !== snapshot.live?.error ? snapshot.error : "");
  const timeline = useMemo(() => happyShowmatch(snapshot.live?.timeline ?? null), [snapshot.live?.timeline]);
  const { view, playback } = useShowmatchPlayback(timeline,
    { createdGame: controller.createdGameId,
      connected: connected && snapshot.live?.status !== "paused" });
  const audio = useShowmatchAudio(view,
    showmatchAudioAllowed(connected, snapshot.live?.status, view),
    { voiceProfiles: snapshot.live?.role_labels?.map((role) => role.voice_profile),
      lobbyMusic: ["paused", "stopped", "error"].includes(serviceStatus ?? "") });
  const state = view.state;
  const play = state?.kind === "play" ? state : null;
  const bid = state?.kind === "bid" ? state : null;
  const segment = view.timeline?.segments.find((item) => item.kind === "play");
  const playTimeline = segment?.kind === "play" ? segment.timeline : null;
  const lift = play ? liftAt(playTimeline, play.localTimeMs) : null;
  const selection = lift && segment?.kind === "play" ? { ...lift,
    seat: segment.engine_to_physical[lift.seat] } : null;
  const dramaTime = play && segment?.kind === "play"
    ? segment.start_ms + sourceTime(playTimeline, play.localTimeMs) : view.time;
  return <DramaProvider live={snapshot.live}>
    <HappyLayout mode="happy" game={snapshot.game} connected={connected} audio={audio}
      active={serviceStatus === "running"}
      limited={snapshot.config?.budget_limit_enabled !== false}
      multiplier={bid?.overlay.bid_multiplier ?? play?.bid.bid_multiplier ?? 1}
      score={String(play?.state.overlay.scores[0] ?? 0)}
      scores={play?.state.overlay.scores}
      lineup={snapshot.live?.roster.map((seat) => `${seat.display_name}${seat.model_id ? ` · ${seat.model_id}` : ""}`).join(" / ") ?? players.map(modelLabel).join(" / ")}
      seatNames={state?.seats.map((seat) => seat.display_name) ?? players.map((kind) => ROSTER[kind])}
      fault={requestFault || (serviceStatus !== "running" ? gameFault : "")}
      notice={serviceStatus === "running" ? gameFault : ""}
      budgetLocked={snapshot.config?.spending_blocked}
      attention={Boolean(snapshot.config?.spending_blocked)}
      stop={snapshot.game === snapshot.service?.active?.game_id && ["running", "paused", "error"].includes(serviceStatus ?? "") ? () => void controller.control("stop") : undefined}
      busy={snapshot.busy || snapshot.uncertain || snapshot.connection !== "ready"}
      providersSaved={controller.reconnect}
      reconnect={controller.reconnect}
      reconnectBusy={snapshot.busy}
      settings={<>
        <ShowmatchControls snapshot={snapshot} controller={controller} players={players} change={setPlayers} />
        <ShowmatchInfo snapshot={snapshot} controller={controller} />
        <ShowmatchTransport view={view} playback={playback} audio={audio} hideAudio />
        {snapshot.game !== snapshot.service?.active?.game_id && snapshot.service?.active
          && <button onClick={controller.watch}>观看当前服务对局</button>}
      </>}>
      <HappyTable mode="happy" state={play ? { ...play.state, timeMs: play.timeMs } : null}
        selection={selection} dramaTime={dramaTime} skipSelection={playback.finishSelection}
        bid={bid} seats={state?.seats} duration={view.timeline?.duration_ms ?? 0}
        time={view.time} playing={view.playing} hud={play ? showmatchHud(play) : null}
        idleNames={players} />
    </HappyLayout>
  </DramaProvider>;
}
export function ShowmatchPage({ api }: { api?: ShowmatchApi }) {
  if (new URLSearchParams(location.search).get("arena") === "stage")
    return <ShowmatchStageView search={location.search} api={api} />;
  return <ProviderCatalog><ShowmatchHome api={api} /></ProviderCatalog>;
}
