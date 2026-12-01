/** Minimal Chinese entry point: a visible table and a single game setup panel. */
import { useMemo, useState } from "react";
import { HappyLayout } from "./happy/HappyLayout";
import { HappyTable } from "./happy/HappyTable";
import { PlaybackControls } from "./PlaybackControls";
import { ROSTER } from "./roster";
import { ArenaStageView } from "./ArenaStageView";
import { ServiceControls } from "./ServiceControls";
import { SessionInfo } from "./SessionInfo";
import { SetupControls } from "./SetupControls";
import { MIXED, type ArenaApi, type Players } from "./types";
import { useArena } from "./use-arena";
import { usePlayback } from "./use-playback";
import { useHud } from "./use-hud";
import { useArenaAudio } from "./use-arena-audio";
import { DramaProvider } from "../stage/overlay/drama";
import "./arena.css";
import "./transport.css";
import { happyTimeline, liftAt, sourceTime } from "./happy/timing";
import { buildHudFacts } from "./hud-facts";
import { evaluate } from "../timeline/evaluate";

function ArenaHome({ api }: { api?: ArenaApi }) {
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
  const audio = useArenaAudio(view, playback, audible);
  const [players, setPlayers] = useState<Players>(() => [...MIXED]);
  const game = snapshot.live?.game_id ?? snapshot.status?.active_game_id ?? null;
  return <DramaProvider live={snapshot.live}>
    <HappyLayout mode="classic" game={game} connected={connected} audio={audio}
      active={["running", "paused", "error"].includes(snapshot.live?.status ?? snapshot.status?.status ?? "idle")}
      limited={snapshot.status?.budget_limit_enabled !== false}
      lineup={view.timeline?.seats.map((seat) => seat.display_name).join(" / ") ?? players.map((kind) => ROSTER[kind]).join(" / ")}
      seatNames={view.timeline?.seats.map((seat) => seat.display_name) ?? players.map((kind) => ROSTER[kind])}
      score={String(view.state?.overlay.scores[0] ?? 0)}
      scores={view.state?.overlay.scores}
      attention={Boolean(snapshot.error || snapshot.status?.spending_blocked)}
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
  return <ArenaHome api={api} />;
}
