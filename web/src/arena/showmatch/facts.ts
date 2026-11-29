/** Append-only facts in two independent cursor domains; metrics remain fresh. */
import type { ShowmatchLive, ShowmatchTimeline } from "../../shared/types";
import { immutableCopy } from "../../timeline/state";
import { decodeLive, ShowmatchError } from "./decode";
export function canonical(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
  if (value !== null && typeof value === "object")
    return `{${Object.entries(value).sort(([a], [b]) => a.localeCompare(b))
      .map(([key, item]) => `${JSON.stringify(key)}:${canonical(item)}`).join(",")}}`;
  return JSON.stringify(value);
}
function monotonic(before: ShowmatchLive, after: ShowmatchLive): void {
  const old = before.cursor;
  const next = after.cursor;
  if (old && (!next || next.journal_seq < old.journal_seq
    || (old.engine_seq !== null && (next.engine_seq === null
      || next.engine_seq < old.engine_seq))))
    throw new ShowmatchError("直播事实暂时落后，画面已保留");
  if (canonical(before.roster) !== canonical(after.roster))
    throw new ShowmatchError("物理席身份发生矛盾，画面已保留");
  if (before.engine_to_physical && canonical(before.engine_to_physical)
    !== canonical(after.engine_to_physical))
    throw new ShowmatchError("地主映射发生矛盾，画面已保留");
  if (old && next && canonical(old) === canonical(next)) {
    const fields = ["bid_view", "play_view", "phase",
      "landlord_physical_seat"] as const;
    if (fields.some((field) => canonical(before[field]) !== canonical(after[field])))
      throw new ShowmatchError("同游标事实发生矛盾，画面已保留");
  }
}
function entries(timeline: ShowmatchTimeline): [string, string][] {
  return timeline.segments.flatMap((segment): [string, string][] => {
    if (segment.kind === "bid") return segment.clips.filter((clip) =>
      clip.duration_ms > 0).map((clip) => [
      `bid:${clip.source.seq}:${clip.id}`, canonical({ start: clip.start_ms,
        track: clip.track, source: clip.source, payload: clip.payload }),
    ]);
    return segment.timeline.clips.filter((clip) => clip.duration_ms > 0)
      .map((clip) => [`play:${clip.event_seq}:${clip.id}`, canonical({
        start: clip.start_ms, track: clip.track, payload: clip.payload,
      })]);
  });
}
export class ShowmatchFacts {
  private game = "";
  private known = new Map<string, string>();
  accept(incoming: ShowmatchLive, previous: ShowmatchLive | null): ShowmatchLive {
    decodeLive(incoming, incoming.game_id);
    if (previous) {
      if (previous.game_id !== incoming.game_id) throw new ShowmatchError("对局不匹配");
      monotonic(previous, incoming);
    }
    const timeline = incoming.timeline;
    const prior = previous?.timeline;
    if (!timeline && prior) {
      if (!incoming.error) throw new ShowmatchError("时间轴未确认，画面已保留");
      return immutableCopy({ ...incoming, timeline: prior });
    }
    if (timeline && prior && (timeline.rev ?? 1) < (prior.rev ?? 1))
      throw new ShowmatchError("时间轴版本暂时落后");
    if (this.game !== incoming.game_id) this.known.clear();
    let next: [string, string][] = [];
    if (timeline) next = entries(timeline);
    if (prior && timeline && previous && canonical(previous.cursor)
      === canonical(incoming.cursor) && canonical(entries(prior)) !== canonical(next))
      throw new ShowmatchError("同游标不能追加新的双流事实");
    if (next.some(([key, value]) => this.known.has(key)
      && this.known.get(key) !== value)) throw new ShowmatchError("已知双流事实发生矛盾");
    if (prior) this.checkPrefix(prior, timeline!);
    this.game = incoming.game_id;
    next.forEach(([key, value]) => this.known.set(key, value));
    return immutableCopy(incoming);
  }
  private checkPrefix(before: ShowmatchTimeline, after: ShowmatchTimeline): void {
    const available = new Map(entries(after));
    if (entries(before).some(([key, value]) => available.get(key) !== value))
      throw new ShowmatchError("双流前缀缺失或改写，画面已保留");
    const oldPlay = before.segments[1];
    const play = after.segments[1];
    if (oldPlay?.kind === "play" && (play?.kind !== "play"
      || oldPlay.start_ms !== play.start_ms
      || canonical(oldPlay.engine_to_physical) !== canonical(play.engine_to_physical)))
      throw new ShowmatchError("正式段映射或起点发生矛盾");
  }
}
