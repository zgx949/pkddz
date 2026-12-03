/** Look ahead on the presentation clock, without changing the wire timeline. */
import type { Clip } from "../../shared/types";
import type { AudioClip, Immutable } from "../../timeline/state";

export function upcomingAudio(clips: readonly Clip[], time: number,
  windowMs = 12000): readonly Immutable<AudioClip>[] {
  return clips.filter((clip): clip is AudioClip =>
    clip.track.startsWith("audio:") && clip.start_ms + clip.duration_ms > time
    && clip.start_ms <= time + windowMs).slice(0, 24);
}
