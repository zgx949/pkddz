/** Standalone read-only screen; importing this component causes no audio IO. */
import { useEffect, useMemo, useSyncExternalStore } from "react";
import { stageGame } from "../arena/session/game-id";
import { createShowmatchApi, type ShowmatchApi } from "../api/showmatch/api";
import { ReadOnlyShowmatch } from "../showmatch/session/readonly";
import { useShowmatchPlayback } from "../showmatch/session/use-showmatch";
import { ShowmatchTable } from "../table/broadcast/ShowmatchTable";
import { SHOW_STATUS, ShowmatchThinking } from "../controls/showmatch/ShowmatchInfo";
import { useShowmatchAudio } from "../showmatch/view/use-showmatch-audio";
import { showmatchAudioAllowed } from "../showmatch/view/audio-policy";
import { StageAudioControl } from "../audio/StageAudioControl";
import "../controls/showmatch/showmatch.css";
import { DramaProvider, DramaToggle } from "../table/drama/drama";
export function ShowmatchStageView({ search, api }: {
  search: string; api?: Pick<ShowmatchApi, "live">;
}) {
  const game = stageGame(search);
  const reader = useMemo(() => new ReadOnlyShowmatch(game,
    api ?? createShowmatchApi()), [game, api]);
  const snapshot = useSyncExternalStore(reader.subscribe, reader.getSnapshot);
  const { view } = useShowmatchPlayback(snapshot.live?.timeline ?? null,
    { connected: !snapshot.error && snapshot.live?.status !== "paused" });
  const audio = useShowmatchAudio(view,
    showmatchAudioAllowed(!snapshot.error && !!snapshot.live && !snapshot.live.error,
      snapshot.live?.status, view),
    { voiceProfiles: snapshot.live?.role_labels?.map((role) => role.voice_profile) });
  useEffect(() => { reader.start(); return reader.stop; }, [reader]);
  let note = "正在获取叫抢画面";
  if (!game) note = "未指定有效对局，请从叫抢首页打开本局大屏";
  else if (snapshot.error) note = snapshot.error;
  else if (snapshot.live) note = SHOW_STATUS[snapshot.live.status];
  return <DramaProvider live={snapshot.live}><main className="arena-screen showmatch-screen" aria-label="叫抢只读大屏">
    <ShowmatchTable view={view} />
    <div className="arena-screen-status" aria-live="polite"><p>{note}</p>
      <DramaToggle />
      <StageAudioControl audio={audio} />
      {!snapshot.error && <ShowmatchThinking live={snapshot.live} />}
      {snapshot.live && <span>模型调用 {snapshot.live.calls} 次</span>}
    </div>
  </main></DramaProvider>;
}
