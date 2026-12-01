/** Two-source presentation cursors; append reads cannot skip unobserved cues. */
import type { ShowmatchTimeline } from "../../shared/types";
export interface ShowCue { key: string; start: number; end: number }
export function showCues(timeline: ShowmatchTimeline): ShowCue[] {
  return timeline.segments.flatMap((segment): ShowCue[] => {
    if (segment.kind === "bid") return segment.clips.filter((clip) =>
      clip.track === "bid.action" && clip.duration_ms > 0).map((clip) => ({
      key: `bid:${clip.source.seq}:${clip.id}`, start: clip.start_ms,
      end: clip.start_ms + clip.duration_ms,
    }));
    return segment.timeline.clips.filter((clip) => clip.duration_ms > 0
      && (clip.track === "subtitle" || clip.track.startsWith("anim:")
        || clip.id.endsWith(":happy-lift")))
      .map((clip) => ({ key: `play:${clip.event_seq}:${clip.id}`,
        start: segment.start_ms + clip.start_ms,
        end: segment.start_ms + clip.start_ms + clip.duration_ms }));
  }).sort((left, right) => left.start - right.start);
}
export class ShowmatchProgress {
  private seen = new Set<string>();
  reset(timeline: ShowmatchTimeline | null, fromStart: boolean): number {
    this.seen.clear();
    if (!timeline || fromStart) return 0;
    const cues = showCues(timeline);
    const latest = cues.at(-1);
    const group = latest?.key.split(":").slice(0, 2).join(":");
    const selection = cues.find((cue) => cue.key.startsWith(`${group}:`)
      && cue.key.endsWith(":happy-lift"));
    const time = selection?.start ?? latest?.start ?? timeline.duration_ms;
    cues.filter((cue) => cue.start < time).forEach((cue) => this.seen.add(cue.key));
    return time;
  }
  observe(timeline: ShowmatchTimeline, time: number): void {
    showCues(timeline).filter((cue) => cue.start <= time)
      .forEach((cue) => this.seen.add(cue.key));
  }
  advance(timeline: ShowmatchTimeline, from: number, target: number): number {
    const next = showCues(timeline).find((cue) => !this.seen.has(cue.key)
      && cue.start > from && cue.start <= target);
    return Math.min(target, next?.start ?? target);
  }
  position(timeline: ShowmatchTimeline, time: number): number {
    const next = showCues(timeline).find((cue) => !this.seen.has(cue.key));
    if (next) return Math.min(time, next.start);
    return time;
  }
}
