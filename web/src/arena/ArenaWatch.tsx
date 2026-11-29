/** Homepage-only sound control beside the existing picture transport. */
import { StageAudioControl } from "../stage/audio/StageAudioControl";
import type { AudioControl } from "../stage/audio/useStageAudio";
import type { HudFacts } from "../stage/overlay/hud-facts";
import { ArenaTable } from "./ArenaTable";
import { PlaybackControls } from "./PlaybackControls";
import type { ArenaPlayback, ArenaPlaybackState } from "./playback";
import "./audio-control.css";

export function ArenaWatch({ view, playback, hud, audio }: {
  view: ArenaPlaybackState; playback: ArenaPlayback;
  hud: HudFacts; audio: AudioControl;
}) {
  return <section className="arena-watch" aria-label="牌桌与回放">
    <ArenaTable view={view} hud={hud} />
    <div className="arena-audio-bar" aria-label="本地声音">
      <StageAudioControl audio={audio} />
      <small>默认静音 · 开启后声音跟随画面速度</small>
    </div>
    <PlaybackControls view={view} playback={playback} />
  </section>;
}
