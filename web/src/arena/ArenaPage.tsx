/** Minimal Chinese entry point: a visible table and a single game setup panel. */
import { useState } from "react";
import { ArenaWatch } from "./ArenaWatch";
import { ArenaStageView } from "./ArenaStageView";
import { ServiceControls } from "./ServiceControls";
import { SessionInfo } from "./SessionInfo";
import { SetupControls } from "./SetupControls";
import { MIXED, type ArenaApi, type Players } from "./types";
import { useArena } from "./use-arena";
import { usePlayback } from "./use-playback";
import { useHud } from "./use-hud";
import { useArenaAudio } from "./use-arena-audio";
import { DramaProvider, DramaToggle } from "../stage/overlay/drama";
import "./arena.css";
import "./transport.css";

function ArenaHeader({ game }: { game: string | null }) {
  const href = `/?arena=stage&game=${encodeURIComponent(game ?? "")}`;
  return (
    <header className="arena-header">
      <a className="arena-logo" href="/">
        PKDDZ<span>AI 斗地主擂台</span>
      </a>
      <nav aria-label="主导航">
        {game && (
          <a target="_blank" rel="noopener noreferrer" href={href}>
            本局大屏 ↗
          </a>
        )}
        <a href={game ? `/director?game_id=${encodeURIComponent(game)}` : "/director"}>专业导演台 ↗</a>
        <a href="/stage" target="_blank" rel="noopener noreferrer">
          专业舞台 ↗
        </a>
      </nav>
    </header>
  );
}
function Heading() {
  return (
    <div className="arena-heading">
      <div>
        <p>AI 对局 · 一键开场</p>
        <h1>选好选手，看一场斗地主。</h1>
      </div>
      <span>每一手，尽收眼底。</span>
    </div>
  );
}
function ArenaHome({ api }: { api?: ArenaApi }) {
  const { snapshot, controller } = useArena(api);
  const { view, playback } = usePlayback(snapshot.live?.timeline ?? null,
    controller.createdGameId);
  const connected = snapshot.connection === "ready" && !snapshot.error;
  const hud = useHud(view, snapshot.live, { connected });
  const audible = connected && !snapshot.live?.error
    && !["paused", "stopped"].includes(snapshot.live?.status ?? "stopped");
  const audio = useArenaAudio(view, playback, audible);
  const [players, setPlayers] = useState<Players>(() => [...MIXED]);
  return (
    <DramaProvider live={snapshot.live}><main className="arena-shell">
      <ArenaHeader game={snapshot.live?.game_id ?? snapshot.status?.active_game_id ?? null} />
      <Heading />
      <div className="arena-layout">
        <ArenaWatch view={view} playback={playback} hud={hud} audio={audio} />
        <aside className="arena-controls" aria-label="开局与实时信息">
          <DramaToggle />
          <SetupControls
            players={players}
            change={setPlayers}
            snapshot={snapshot}
            controller={controller}
          />
          <ServiceControls snapshot={snapshot} controller={controller} />
          <SessionInfo snapshot={snapshot} controller={controller} state={view.state} />
        </aside>
      </div>
      <footer className="arena-footer">
        选手按真实服务配置运行 · 每次点击只开始一局
      </footer>
    </main></DramaProvider>
  );
}

export function ArenaPage({ api }: { api?: ArenaApi }) {
  const { search } = window.location;
  if (new URLSearchParams(search).get("arena") === "stage")
    return <ArenaStageView search={search} api={api} />;
  return <ArenaHome api={api} />;
}
