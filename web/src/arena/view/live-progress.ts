/** Presentation progress for committed actions; never folds or alters game facts. */
import type { Clip, Timeline } from "../../shared/types";
import type { StageState } from "../../timeline/state";

const CATCH_UP_MS = 1500;
function cueKey(clip: Clip): string {
  return `${clip.event_seq}:${clip.track}`;
}
function cues(timeline: Timeline): Clip[] {
  return timeline.clips
    .filter(
      (clip) =>
        clip.duration_ms > 0 &&
        (clip.track === "subtitle" ||
          (clip.track.startsWith("anim:") &&
            "anim" in clip.payload &&
            clip.payload.anim === "play_card") ||
          (clip.track === "pause" && clip.id.endsWith(":happy-lift"))),
    )
    .sort(
      (left, right) =>
        left.start_ms - right.start_ms || left.event_seq - right.event_seq,
    );
}
function latestStart(timeline: Timeline): number {
  const latest = Math.max(...timeline.clips.map((clip) => clip.event_seq));
  return Math.min(
    ...timeline.clips
      .filter((clip) => clip.event_seq === latest)
      .map((clip) => clip.start_ms),
  );
}
function openingEnd(timeline: Timeline): number {
  const deal = timeline.clips.find((clip) => clip.track === "overlay"
    && clip.payload.status === "DEALT" && clip.start_ms === 0
    && clip.duration_ms > 0);
  return deal?.duration_ms ?? 0;
}
export class LiveProgress {
  private seen = new Set<string>();
  private floor = -1;
  private active: number | null = null;
  private time = 0;
  private openingEnd = 0;
  reset(timeline: Timeline | null, options: { fromStart?: boolean } = {}): void {
    this.seen.clear();
    this.active = null;
    this.time = 0;
    this.floor = -1;
    this.openingEnd = 0;
    if (!timeline) return;
    if (options.fromStart) {
      this.openingEnd = openingEnd(timeline);
      return;
    }
    const actions = cues(timeline);
    // Initial attachment shows the latest action rather than replaying past games.
    this.floor = Math.max(...timeline.clips.map((clip) => clip.event_seq));
    if (actions.length)
      this.floor = Math.max(...actions.map((clip) => clip.event_seq)) - 1;
  }
  /** Revisions may shorten a real opening, never extend or reopen it. */
  opening(timeline: Timeline): number {
    this.openingEnd = Math.min(this.openingEnd, openingEnd(timeline));
    if (this.time >= this.openingEnd) this.openingEnd = 0;
    return this.openingEnd;
  }
  clearOpening(): void { this.openingEnd = 0; }
  private pending(timeline: Timeline): Clip[] {
    return cues(timeline).filter(
      (clip) => clip.event_seq > this.floor && !this.seen.has(cueKey(clip)),
    );
  }
  private mark(clip: Clip): void {
    if (clip.event_seq <= this.floor) return;
    this.seen.add(cueKey(clip));
    this.active = clip.event_seq;
  }
  observe(state: StageState): void {
    this.time = state.timeMs;
    state.characters.forEach((character) => {
      if (character.anim === "play_card" && character.active && character.clip)
        this.mark(character.clip);
    });
    state.subtitles.forEach(({ clip }) => this.mark(clip));
    state.pauses.filter(({ clip }) => clip.id.endsWith(":happy-lift"))
      .forEach(({ clip }) => this.mark(clip));
  }
  /** A seek leaves the action already on screen; future actions stay pending. */
  dismiss(timeline: Timeline | null): void {
    if (timeline)
      cues(timeline)
        .filter((clip) => clip.event_seq === this.active)
        .forEach((clip) => this.mark(clip));
    this.active = null;
  }
  position(timeline: Timeline): number {
    const time = Math.min(this.time, timeline.duration_ms);
    if (time < this.opening(timeline)) return time;
    const next = this.pending(timeline)[0];
    if (!next) return Math.max(time, latestStart(timeline));
    const current = cues(timeline).filter((clip) => clip.event_seq === this.active);
    if (
      current.some(
        (clip) => clip.start_ms <= time && time < clip.start_ms + clip.duration_ms,
      )
    )
      return time;
    return next.start_ms;
  }
  /** A frame may speed through dead time but cannot jump over an unseen cue. */
  advance(timeline: Timeline, from: number, target: number): number {
    const end = this.opening(timeline);
    if (from < end) return Math.min(target, end);
    const next = this.pending(timeline).find(
      (clip) => clip.start_ms > from && clip.start_ms <= target,
    );
    return Math.min(target, next?.start_ms ?? target);
  }
  speed(timeline: Timeline, rate: number): number {
    if (timeline.clips.some((clip) => clip.id.endsWith(":happy-lift")
      && clip.start_ms <= this.time && this.time < clip.start_ms + clip.duration_ms)) return rate;
    return Math.max(rate, (timeline.duration_ms - this.time) / CATCH_UP_MS);
  }
}
