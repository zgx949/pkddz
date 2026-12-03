import { HappyDock } from "../../table/happy/HappyLayout";
/** Explicit replay controls never pause or resume the actual game service. */
import type { CameraPreset } from "../../shared/types";
import { formatTime } from "../../table/overlay/StageOverlay";
import type { ArenaPlayback, ArenaPlaybackState } from "../../arena/view/playback";

const cameras: { value: CameraPreset; label: string }[] = [
  { value: "wide", label: "全桌" },
  { value: "top", label: "俯视" },
  { value: "closeup_0", label: "地主" },
  { value: "closeup_1", label: "农民甲" },
  { value: "closeup_2", label: "农民乙" },
];
interface PlaybackProps {
  view: ArenaPlaybackState;
  playback: ArenaPlayback;
}
function CameraControls({
  view,
  playback,
}: {
  view: ArenaPlaybackState;
  playback: ArenaPlayback;
}) {
  return (
    <div className="arena-cameras" role="group" aria-label="画面镜头">
      <button onClick={() => playback.camera(null)} aria-pressed={view.camera === null}>
        自动镜头
      </button>
      {cameras.map(({ value, label }) => (
        <button
          key={value}
          onClick={() => playback.camera(value)}
          aria-pressed={view.camera === value}
        >
          {label}
        </button>
      ))}
    </div>
  );
}
function ReplayTransport({ view, playback }: PlaybackProps) {
  let playLabel = "播放回放";
  if (view.playing) playLabel = "暂停画面";
  return (
    <div className="arena-playback-bottom">
      <HappyDock><button disabled={!view.timeline} onClick={playback.toggle}>
        {playLabel}
      </button></HappyDock>
      <label>
        画面速度{" "}
        <select
          value={view.rate}
          onChange={(event) => playback.speed(Number(event.target.value))}
        >
          {[0.5, 1, 2, 4].map((rate) => (
            <option key={rate} value={rate}>
              {rate}×
            </option>
          ))}
        </select>
      </label>
      <small>画面回放不影响对局运行</small>
    </div>
  );
}
export function PlaybackControls({ view, playback }: PlaybackProps) {
  const duration = view.timeline?.duration_ms ?? 0;
  const modes = { live: "● 跟随直播", replay: "◷ 正在回放" };
  return (
    <section className="arena-playback" aria-label="画面播放控制">
      <div className="arena-playback-top">
        <strong>{modes[view.mode]}</strong>
        <span>
          {formatTime(view.time)} / {formatTime(duration)}
        </span>
        <HappyDock><button disabled={!view.timeline} onClick={playback.follow}>
          返回直播
        </button></HappyDock>
      </div>
      <label className="arena-seek">
        回看本局
        <input
          type="range"
          min="0"
          max={duration}
          step="1"
          value={view.time}
          disabled={!view.timeline}
          onChange={(event) => playback.seek(Number(event.target.value))}
        />
      </label>
      <ReplayTransport view={view} playback={playback} />
      <CameraControls view={view} playback={playback} />
    </section>
  );
}
