/** Shared homepage and standalone screen policy, independent of audio hooks. */
import type { ShowmatchPlaybackState } from "./playback";

export function showmatchAudioAllowed(connected: boolean, status: string | undefined,
  view: ShowmatchPlaybackState): boolean {
  if (!connected || status === "stopped" || status === "error") return false;
  const unfinished = view.time < (view.timeline?.duration_ms ?? 0);
  return status === "running" || view.mode === "replay"
    || (status === "finished" && unfinished);
}
