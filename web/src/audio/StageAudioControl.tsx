/** Coordinator mounts this opt-in control in the Arena control bar only. */
import { useId } from "react";
import type { AudioControl } from "./useStageAudio";
import { BgmControl } from "./bgm/BgmControl";

/** Accessible native button also receives keyboard-generated trusted clicks. */
export function StageAudioControl({ audio }: { readonly audio: AudioControl }) {
  const issueId = useId();
  const enabled = audio.snapshot.mode === "enabled";
  const disabled = ["unavailable", "disposed"].includes(audio.snapshot.mode);
  let label = "开启声音";
  if (enabled) label = "静音";
  return <span className="stage-audio-control">
    <button type="button" aria-pressed={enabled} disabled={disabled}
      aria-describedby={issueId} onClick={(event) => {
        if (enabled) { audio.mute(); return; }
        void audio.enable(event.nativeEvent);
      }}>{label}</button>
    <span id={issueId} role="status" aria-live="polite">
      {audio.snapshot.issue}
      {disabled && " 当前环境保持静音。"}
    </span>
    {audio.music && <BgmControl music={audio.music} disabled={disabled} />}
  </span>;
}
