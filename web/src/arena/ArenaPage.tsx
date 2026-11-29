/** Minimal Chinese entry point: a visible table and a single game setup panel. */
import { useState } from "react";
import { ArenaTable } from "./ArenaTable";
import { ArenaStageView } from "./ArenaStageView";
import { PlaybackControls } from "./PlaybackControls";
import { ServiceControls } from "./ServiceControls";
import { SessionInfo } from "./SessionInfo";
import { SetupControls } from "./SetupControls";
import { MIXED, type ArenaApi, type Players } from "./types";
import { useArena } from "./use-arena";
import { usePlayback } from "./use-playback";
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
        <a href="/director">专业导演台 ↗</a>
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
  const { view, playback } = usePlayback(snapshot.live?.timeline ?? null);
  const [players, setPlayers] = useState<Players>(() => [...MIXED]);
  return (
    <main className="arena-shell">
      <ArenaHeader game={snapshot.status?.active_game_id ?? null} />
      <Heading />
      <div className="arena-layout">
        <section className="arena-watch" aria-label="牌桌与回放">
          <ArenaTable view={view} />
          <PlaybackControls view={view} playback={playback} />
        </section>
        <aside className="arena-controls" aria-label="开局与实时信息">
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
    </main>
  );
}

export function ArenaPage({ api }: { api?: ArenaApi }) {
  const { search } = window.location;
  if (new URLSearchParams(search).get("arena") === "stage")
    return <ArenaStageView search={search} api={api} />;
  return <ArenaHome api={api} />;
}
