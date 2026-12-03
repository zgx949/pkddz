/** A GET is fresh by fact generation and overlay coverage, never rev alone. */
import type { Timeline } from "../../shared/types";
import { DirectorError } from "./contracts";

export interface ReadStamp {
  selection: number;
  request: number;
  live: number;
  revision?: number;
  initial?: boolean;
}
interface ReadBoundary {
  current(stamp: ReadStamp): boolean;
  live(): number;
  frontier(): number;
  validate(value: Timeline, revision?: number): Timeline;
  next(): Promise<Timeline>;
}
const MAX_READS = 3;
export async function freshTimeline(
  value: Timeline,
  stamp: ReadStamp,
  boundary: ReadBoundary,
): Promise<Timeline | null> {
  let candidate = value;
  for (let attempt = 0; attempt < MAX_READS; attempt++) {
    if (!boundary.current(stamp)) return null;
    const timeline = boundary.validate(candidate, stamp.revision);
    const frontier = Math.max(
      ...timeline.clips
        .filter((clip) => clip.track === "overlay")
        .map((clip) => clip.event_seq),
    );
    const changed = stamp.live !== boundary.live();
    const behind = frontier < boundary.frontier();
    // Initial HTTP reads may already include the buffered live suffix.
    if (!behind && (!changed || stamp.initial)) return timeline;
    if (attempt === MAX_READS - 1 || (attempt > 0 && !changed))
      throw new DirectorError("时间轴尚未追上已知事件，请重新载入核对");
    stamp.live = boundary.live();
    candidate = await boundary.next();
  }
  return null;
}
