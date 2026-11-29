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
function entries(timeline: ShowmatchTimeline, includeZero = false): [string, string][] {
  return timeline.segments.flatMap((segment): [string, string][] => {
    if (segment.kind === "bid") return segment.clips.filter((clip) =>
      includeZero || clip.duration_ms > 0).map((clip) => [
      `bid:${clip.source.seq}:${clip.id}`, canonical({ start: clip.start_ms,
        track: clip.track, source: clip.source, payload: clip.payload }),
    ]);
    return segment.timeline.clips.filter((clip) => includeZero || clip.duration_ms > 0)
      .map((clip) => [`play:${clip.event_seq}:${clip.id}`, canonical({
        start: clip.start_ms, track: clip.track, payload: clip.payload,
      })]);
  });
}
function renderingFacts(timeline: ShowmatchTimeline): string {
  return canonical({ format: timeline.format, game_id: timeline.game_id,
    mode_id: timeline.mode_id, duration_ms: timeline.duration_ms,
    roster: timeline.roster, segments: timeline.segments });
}
function stableStreams(before: ShowmatchLive, after: ShowmatchLive): void {
  if (!before.timeline || !after.timeline || !before.cursor || !after.cursor) return;
  if (before.cursor.journal_seq === after.cursor.journal_seq
    && canonical(before.timeline.segments[0]) !== canonical(after.timeline.segments[0]))
    throw new ShowmatchError("竞叫游标未前进，渲染事实不能改变");
  const play = before.timeline.segments[1];
  if (play && before.cursor.engine_seq === after.cursor.engine_seq
    && canonical(play) !== canonical(after.timeline.segments[1]))
    throw new ShowmatchError("正式游标未前进，渲染事实不能改变");
}
function bidEndpoint(before: ShowmatchTimeline, after: ShowmatchTimeline): void {
  const old = before.segments[0];
  const next = after.segments[0];
  if (old?.kind !== "bid" || next?.kind !== "bid") return;
  const terminal = old.clips.find((clip) => clip.track === "bid.overlay"
    && clip.duration_ms === 0 && clip.start_ms === old.duration_ms);
  if (!terminal) return;
  const replacement = next.clips.find((clip) => clip.track === "bid.overlay"
    && clip.start_ms === terminal.start_ms);
  if (!replacement || replacement.source.seq < terminal.source.seq
    || (replacement.source.seq === terminal.source.seq
      && replacement.id !== terminal.id))
    throw new ShowmatchError("已确认竞叫末快照缺少合法后继");
}
export class ShowmatchFacts {
  private game = "";
  private known = new Map<string, string>();
  accept(incoming: ShowmatchLive, previous: ShowmatchLive | null): ShowmatchLive {
    decodeLive(incoming, incoming.game_id);
    if (previous) {
      if (previous.game_id !== incoming.game_id) throw new ShowmatchError("对局不匹配");
      monotonic(previous, incoming);
      stableStreams(previous, incoming);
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
    if (timeline) next = entries(timeline, true);
    if (prior && timeline && previous && canonical(previous.cursor)
      === canonical(incoming.cursor)
      && renderingFacts(prior) !== renderingFacts(timeline))
      throw new ShowmatchError("同游标渲染事实发生矛盾，画面已保留");
    if (next.some(([key, value]) => this.known.has(key)
      && this.known.get(key) !== value)) throw new ShowmatchError("已知双流事实发生矛盾");
    if (prior) this.checkPrefix(prior, timeline!);
    this.game = incoming.game_id;
    next.forEach(([key, value]) => this.known.set(key, value));
    return immutableCopy(incoming);
  }
  private checkPrefix(before: ShowmatchTimeline, after: ShowmatchTimeline): void {
    if (canonical(before.roster) !== canonical(after.roster))
      throw new ShowmatchError("渲染物理席身份发生矛盾，画面已保留");
    bidEndpoint(before, after);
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
