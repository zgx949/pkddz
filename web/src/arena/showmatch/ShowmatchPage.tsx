/** Explicit mode entry; legacy /, /stage and /director keep their existing owners. */
import { ShowmatchStageView } from "./ShowmatchStageView";
import { ShowmatchTable } from "./ShowmatchTable";
import { ShowmatchControls } from "./ShowmatchControls";
import { ShowmatchTransport } from "./ShowmatchTransport";
import { ShowmatchInfo } from "./ShowmatchInfo";
import { useShowmatch, useShowmatchPlayback } from "./use-showmatch";
import { showmatchAudioAllowed, useShowmatchAudio } from "./use-showmatch-audio";
import type { ShowmatchApi } from "./api";
import { DramaProvider, DramaToggle } from "../../stage/overlay/drama";
import "../arena.css";
import "../transport.css";
import "./showmatch.css";
function ShowmatchHome({ api }: { api?: ShowmatchApi }) {
  const { snapshot, controller } = useShowmatch(api);
  const connected = snapshot.connection === "ready" && !snapshot.error;
  const { view, playback } = useShowmatchPlayback(snapshot.live?.timeline ?? null,
    { createdGame: controller.createdGameId,
      connected: connected && snapshot.live?.status !== "paused" });
  const audio = useShowmatchAudio(view,
    showmatchAudioAllowed(connected, snapshot.live?.status, view));
  const href = `/?mode=happy-call-rob&arena=stage&game=${snapshot.game ?? ""}`;
  return <DramaProvider live={snapshot.live}><main className="arena-shell showmatch-shell">
    <header className="arena-header"><a className="arena-logo" href="/">PKDDZ
      <span>欢乐叫抢地主</span></a><nav aria-label="主导航">
      {snapshot.game && <a href={href} target="_blank" rel="noopener noreferrer">
        本局大屏 ↗</a>}
      <a href={snapshot.game ? `/director?game_id=${encodeURIComponent(snapshot.game)}` : "/director"}>导演台 ↗</a>
      <a href="/">正式赛首页</a>
    </nav></header>
    <div className="arena-heading"><div><p>先叫抢，再出牌</p>
      <h1>地主谁来当？看选手自己抢。</h1></div></div>
    <div className="arena-layout"><section className="arena-watch">
      <ShowmatchTable view={view} />
      <ShowmatchTransport view={view} playback={playback} audio={audio} />
    </section><aside className="arena-controls">
      <DramaToggle />
      <ShowmatchControls snapshot={snapshot} controller={controller} />
      <ShowmatchInfo snapshot={snapshot} controller={controller} />
      {snapshot.game !== snapshot.service?.active?.game_id && snapshot.service?.active
        && <button onClick={controller.watch}>观看当前服务对局</button>}
    </aside></div>
  </main></DramaProvider>;
}
export function ShowmatchPage({ api }: { api?: ShowmatchApi }) {
  if (new URLSearchParams(location.search).get("arena") === "stage")
    return <ShowmatchStageView search={location.search} api={api} />;
  return <ShowmatchHome api={api} />;
}
