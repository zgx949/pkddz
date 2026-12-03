import { HappyDock } from "../../table/happy/HappyLayout";
/** Presentation-only replay controls, independent from service pause/resume. */
import type { CameraPreset } from "../../shared/types";
import { StageAudioControl } from "../../audio/StageAudioControl";
import type { AudioControl } from "../../audio/useStageAudio";
import { formatTime } from "../../table/overlay/StageOverlay";
import type { ShowmatchPlayback, ShowmatchPlaybackState } from "../../showmatch/view/playback";
export function ShowmatchTransport({ view, playback, audio, hideAudio = false }: {
  view: ShowmatchPlaybackState; playback: ShowmatchPlayback; audio: AudioControl; hideAudio?: boolean;
}) {
  let label = "播放回放";
  if (view.playing) label = "暂停画面";
  return <div className="showmatch-transport" aria-label="本局回放控制">
    <HappyDock><button onClick={playback.toggle} disabled={!view.timeline}>{label}</button>
    <button onClick={playback.follow} disabled={!view.timeline}>跟随直播</button>
    </HappyDock>
    <input aria-label="演出进度" type="range" min={0}
      max={view.timeline?.duration_ms ?? 0} value={view.time}
      onChange={(event) => playback.seek(Number(event.target.value))} />
    <output>{formatTime(view.time)}</output>
    <select aria-label="播放速度" value={view.rate}
      onChange={(event) => playback.speed(Number(event.target.value))}>
      {[.5, 1, 2, 4].map((rate) => <option key={rate} value={rate}>{rate}×</option>)}
    </select>
    <select aria-label="镜头" value={view.camera ?? "auto"}
      onChange={(event) => {
        let preset: CameraPreset | null = null;
        if (event.target.value !== "auto") preset = event.target.value as CameraPreset;
        playback.camera(preset);
      }}>
      <option value="auto">自动镜头</option><option value="wide">全景</option>
      <option value="top">俯视</option><option value="closeup_0">下方席</option>
      <option value="closeup_1">左方席</option><option value="closeup_2">右方席</option>
    </select>
    {!hideAudio && <StageAudioControl audio={audio} />}
  </div>;
}
