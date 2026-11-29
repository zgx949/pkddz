/** Standalone Arena screen: valid game IDs issue only same-origin GET live reads. */
import { useEffect, useMemo, useSyncExternalStore } from "react";
import { createArenaApi } from "./api";
import { ArenaTable } from "./ArenaTable";
import { stageGame } from "./game-id";
import { ReadOnlyLive } from "./readonly-live";
import { Thinking, usd } from "./SessionInfo";
import { STATUS_NAMES, type ArenaApi } from "./types";
import { usePlayback } from "./use-playback";
import { useHud } from "./use-hud";
import "./hud-integration.css";

export function ArenaStageView({ search, api }: { search: string; api?: ArenaApi }) {
  const game = stageGame(search);
  const reader = useMemo(
    () => new ReadOnlyLive(game, api ?? createArenaApi()),
    [api, game],
  );
  const snapshot = useSyncExternalStore(reader.subscribe, reader.getSnapshot);
  const { view } = usePlayback(snapshot.live?.timeline ?? null);
  const hud = useHud(view, snapshot.live, {
    connected: !snapshot.checking && !snapshot.error,
  });
  useEffect(() => {
    reader.start();
    return reader.stop;
  }, [reader]);
  let note = "正在获取本局直播画面";
  if (game === null) note = "未指定有效对局，请从首页打开「本局大屏」";
  else if (snapshot.error) note = snapshot.error;
  else if (snapshot.live) note = STATUS_NAMES[snapshot.live.status];
  let thinking = snapshot.live;
  if (snapshot.error) thinking = null;
  return (
    <main className="arena-screen" aria-label="Arena 只读大屏">
      <ArenaTable view={view} hud={hud} emptyNote="尚未获取到本局画面" />
      <div className="arena-screen-status" aria-live="polite">
        <p>{note}</p>
        <Thinking live={thinking} />
        {snapshot.live && (
          <span>
            模型调用 {snapshot.live.calls} 次 · 本局费用 {usd(snapshot.live.cost_usd)}
          </span>
        )}
      </div>
    </main>
  );
}
