/** Minimal Chinese entry point: a visible table and a single game setup panel. */
import { useMemo, useState } from "react";
import { HappyLayout } from "../table/happy/HappyLayout";
import { HappyTable } from "../table/happy/HappyTable";
import { PlaybackControls } from "../controls/arena/PlaybackControls";
import { ROSTER } from "../controls/settings/roster";
import { ArenaStageView } from "./ArenaStageView";
import { ServiceControls } from "../controls/arena/ServiceControls";
import { SessionInfo } from "../controls/arena/SessionInfo";
import { SetupControls } from "../controls/arena/SetupControls";
import { MIXED, type ArenaApi, type Players } from "../arena/session/types";
import { useArena } from "../arena/session/use-arena";
import { usePlayback } from "../arena/view/use-playback";
import { useHud } from "../arena/view/use-hud";
import { useArenaAudio } from "../arena/view/use-arena-audio";
import { DramaProvider } from "../table/drama/drama";
import "../controls/arena/arena.css";
import "../controls/arena/transport.css";
import { happyTimeline, liftAt, sourceTime } from "../table/happy/timing";
import { buildHudFacts } from "../arena/view/hud-facts";
import { evaluate } from "../timeline/evaluate";
import { ProviderCatalog, useModelLabel } from "../controls/settings/ProviderSettings";
import { useGameModels } from "../audit/inspection/use-game-models";
import { isModel } from "../controls/settings/roster";

function ArenaHome({ api }: { api?: ArenaApi }) {
  const modelLabel = useModelLabel();
  const { snapshot, controller } = useArena(api);
  const timeline = useMemo(() => happyTimeline(snapshot.live?.timeline ?? null), [snapshot.live?.timeline]);
  const { view, playback } = usePlayback(timeline,
    controller.createdGameId);
  const connected = snapshot.connection === "ready" && !snapshot.error;
  const hud = useHud(view, snapshot.live, { connected });
  const lift = liftAt(view.timeline, view.time);
  const selection = lift && view.timeline ? { ...lift,
    ids: buildHudFacts({ ...view, time: lift.at,
      state: evaluate(view.timeline, lift.at) }, snapshot.live).lastMoveCardIds } : null;
  const audible = connected && !snapshot.live?.error
    && !["paused", "stopped"].includes(snapshot.live?.status ?? "stopped");
  const serviceStatus = snapshot.live?.status ?? snapshot.status?.status;
  const gameFault = snapshot.live?.error || snapshot.status?.error
    || (serviceStatus === "error" ? "对局异常中断，请查看调用日志。" : "");
  const audio = useArenaAudio(view, playback, audible, { lobbyMusic: ["paused", "stopped", "error"].includes(serviceStatus ?? "") });
  const [players, setPlayers] = useState<Players>(() => [...MIXED]);
  const game = snapshot.live?.game_id ?? snapshot.status?.active_game_id ?? null;
  const actualModels = useGameModels(game, serviceStatus === "running");
  const lineup = view.timeline ? (snapshot.status?.players ?? players).map((kind, seat) =>
    `${view.timeline?.seats[seat]?.display_name ?? ROSTER[kind]}${isModel(kind) ? ` · ${actualModels[seat] ?? "实际模型待日志确认"}` : ""}`).join(" / ")
    : players.map(modelLabel).join(" / ");
  return <DramaProvider live={snapshot.live}>
    <HappyLayout mode="classic" game={game} connected={connected} audio={audio}
      active={serviceStatus === "running"}
      limited={snapshot.status?.budget_limit_enabled !== false}
      lineup={lineup}
      seatNames={view.timeline?.seats.map((seat) => seat.display_name) ?? players.map((kind) => ROSTER[kind])}
      score={String(view.state?.overlay.scores[0] ?? 0)}
      scores={view.state?.overlay.scores}
      fault={snapshot.error || (serviceStatus !== "running" ? gameFault : "")}
      notice={serviceStatus === "running" ? gameFault : ""}
      budgetLocked={snapshot.status?.spending_blocked}
      attention={Boolean(snapshot.status?.spending_blocked)}
      stop={game && ["running", "paused", "error"].includes(serviceStatus ?? "") ? () => void controller.control("stop") : undefined}
      busy={snapshot.busy || snapshot.uncertainCreate || snapshot.connection !== "ready"}
      providersSaved={controller.reconnect}
      reconnect={controller.reconnect}
      reconnectBusy={snapshot.busy}
      settings={<>
        <SetupControls players={players} change={setPlayers} snapshot={snapshot} controller={controller} />
        <ServiceControls snapshot={snapshot} controller={controller} />
        <SessionInfo snapshot={snapshot} controller={controller} state={view.state} />
        <PlaybackControls view={view} playback={playback} />
      </>}>
      <HappyTable mode="classic" state={view.state} seats={view.timeline?.seats}
        selection={selection} dramaTime={sourceTime(view.timeline, view.time)} skipSelection={playback.finishSelection}
        duration={view.timeline?.duration_ms ?? 0} time={view.time} playing={view.playing}
        hud={hud} idleNames={players.map((kind) => kind)} />
    </HappyLayout>
  </DramaProvider>;
}

export function ArenaPage({ api }: { api?: ArenaApi }) {
  const { search } = window.location;
  if (new URLSearchParams(search).get("arena") === "stage")
    return <ArenaStageView search={search} api={api} />;
  return <ProviderCatalog><ArenaHome api={api} /></ProviderCatalog>;
}
