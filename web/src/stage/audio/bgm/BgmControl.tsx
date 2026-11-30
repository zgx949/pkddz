/** Independent local music preference under the existing master sound switch. */
import { useId } from "react";
import type { MusicControl } from "./types";
import "./control.css";

export function BgmControl({ music, disabled }: {
  music: MusicControl; disabled: boolean;
}) {
  const issue = useId();
  return <span className="bgm-control">
    <label><input type="checkbox" checked={music.snapshot.enabled}
      disabled={disabled} aria-describedby={issue}
      onChange={(event) => music.setEnabled(event.target.checked)} />背景音乐</label>
    <label>音乐音量<input type="range" aria-label="音乐音量" min={0} max={100}
      step={1} value={Math.round(music.snapshot.volume * 100)} disabled={disabled}
      onChange={(event) => music.setVolume(Number(event.target.value) / 100)} /></label>
    <span>{Math.round(music.snapshot.volume * 100)}%</span>
    <span id={issue} aria-live="polite">{music.snapshot.issue}</span>
  </span>;
}
