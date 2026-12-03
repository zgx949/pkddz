/** Standalone Arena screen: valid game IDs issue only same-origin GET live reads. */
import { useEffect, useMemo, useSyncExternalStore } from "react";
import { createArenaApi } from "../api/arena/api";
import { ArenaTable } from "../table/broadcast/ArenaTable";
import { stageGame } from "../arena/session/game-id";
import { ReadOnlyLive } from "../arena/session/readonly-live";
import { Thinking, usd } from "../controls/arena/SessionInfo";
import { STATUS_NAMES, type ArenaApi } from "../arena/session/types";
import { usePlayback } from "../arena/view/use-playback";
import { useHud } from "../arena/view/use-hud";
import { useArenaAudio } from "../arena/view/use-arena-audio";
import { StageAudioControl } from "../audio/StageAudioControl";
import "../table/broadcast/hud-integration.css";
import { DramaProvider, DramaToggle } from "../table/drama/drama";

export function ArenaStageView({ search, api }: { search: string; api?: ArenaApi }) {
  const game = stageGame(search);
  const reader = useMemo(
    () => new ReadOnlyLive(game, api ?? createArenaApi()),
    [api, game],
  );
  const snapshot = useSyncExternalStore(reader.subscribe, reader.getSnapshot);
  const { view, playback } = usePlayback(snapshot.live?.timeline ?? null);
  const audio = useArenaAudio(view, playback,
    !snapshot.error && snapshot.live?.status !== "paused");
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
    <DramaProvider live={snapshot.live}><main className="arena-screen" aria-label="Arena 只读大屏">
      <ArenaTable view={view} hud={hud} emptyNote="尚未获取到本局画面" />
      <div className="arena-screen-status" aria-live="polite">
        <DramaToggle />
        <StageAudioControl audio={audio} />
        <p>{note}</p>
        <Thinking live={thinking} />
        {snapshot.live && (
          <span>
            模型调用 {snapshot.live.calls} 次 · 本局费用 {usd(snapshot.live.cost_usd)}
          </span>
        )}
      </div>
    </main></DramaProvider>
  );
}
