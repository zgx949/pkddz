/** Music scene selection reads the existing picture clock and public state. */
import type { AudioFrame } from "../types";
import type { MusicFrame, MusicTrack } from "./types";

export function musicFrame(frame: AudioFrame): MusicFrame {
  if (frame.music) return frame.music;
  let track: MusicTrack = "lobby";
  if (frame.state && ["PLAYING", "SUSPENDED"].includes(frame.state.overlay.status))
    track = "game";
  let playing = frame.playing;
  if (!frame.state && !frame.identity.gameId) playing = true;
  return { track, playing, timeMs: frame.state?.timeMs ?? 0, rate: frame.rate,
    gameId: frame.identity.gameId, seekId: frame.seekId };
}
