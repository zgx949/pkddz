/** Monotonic fact acceptance, using the original public Timeline validator. */
import type { OverlayPayload, Timeline } from "../../shared/types";
import { isStageTimeline } from "../../table/overlay/contracts";
import { immutableCopy } from "../../timeline/state";
import { ArenaError } from "../session/decode";
import type { ArenaLive } from "../session/types";

function canonical(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
  if (value !== null && typeof value === "object") {
    const data = value as Record<string, unknown>;
    return `{${Object.keys(data)
      .sort()
      .map((key) => `${JSON.stringify(key)}:${canonical(data[key])}`)
      .join(",")}}`;
  }
  return JSON.stringify(value);
}
function historyPrefix(previous: ArenaLive, incoming: ArenaLive): void {
  const before = previous.state.history;
  const after = incoming.state.history;
  if (
    after.length < before.length ||
    !before.every((item, index) => canonical(item) === canonical(after[index]))
  )
    throw new ArenaError("已知出牌记录发生矛盾，画面已保留，请核对服务");
}
function stableState(previous: ArenaLive, incoming: ArenaLive): void {
  if (previous.seq !== incoming.seq) return;
  const fields = [
    "status",
    "turn_id",
    "hands",
    "bottom_cards",
    "landlord_seat",
    "history",
    "seat_map",
    "result",
  ] as const;
  if (
    !fields.every(
      (field) => canonical(previous.state[field]) === canonical(incoming.state[field]),
    )
  )
    throw new ArenaError("同一事实序号的手牌或牌权发生矛盾，画面已保留");
}
function overlayPrefix(before: Timeline, after: Timeline): void {
  const incoming = new Map(
    after.clips
      .filter((clip) => clip.track === "overlay")
      .map((clip) => [clip.event_seq, clip]),
  );
  const durable = before.clips.filter(
    (clip) => clip.track === "overlay" && clip.duration_ms > 0,
  );
  if (
    !durable.every((clip) => {
      const next = incoming.get(clip.event_seq);
      // Re-timing can merge a zero-length snapshot into the next event at that time.
      if (!next) return after.rev > before.rev;
      return (
        next?.track === "overlay" &&
        next.event_seq === clip.event_seq &&
        canonical(next.payload) === canonical(clip.payload)
      );
    })
  )
    throw new ArenaError("已知牌局事实发生矛盾，画面已保留，请核对服务");
}
/** Same seq still carries fresh metrics; lower seq/rev cannot replace current facts. */
export function acceptLive(incoming: ArenaLive, previous: ArenaLive | null): ArenaLive {
  if (previous !== null) {
    if (incoming.game_id !== previous.game_id) throw new ArenaError("直播对局不匹配");
    if (incoming.seq < previous.seq)
      throw new ArenaError("直播事实暂时落后，正在重新核对");
    historyPrefix(previous, incoming);
    stableState(previous, incoming);
  }
  const timeline = incoming.timeline;
  if (timeline === null) {
    if (previous?.timeline) throw new ArenaError("直播时间轴暂未就绪，画面已保留");
    return immutableCopy(incoming);
  }
  const prior = previous?.timeline;
  if (prior && timeline.rev < prior.rev)
    throw new ArenaError("直播版本暂时落后，正在重新核对");
  if (prior && previous.seq === incoming.seq && timeline.rev === prior.rev)
    return Object.freeze({
      ...immutableCopy({ ...incoming, timeline: null }),
      timeline: prior,
    });
  if (
    !isStageTimeline(timeline) ||
    timeline.game_id !== incoming.game_id ||
    timeline.clips.some((clip) => clip.event_seq > incoming.seq)
  )
    throw new ArenaError("直播时间轴校验失败，画面已保留");
  if (prior) overlayPrefix(prior, timeline);
  return immutableCopy(incoming);
}

/** Keep factual payloads after a revision merges their visible projection. */
export class ArenaFacts {
  private game: string | null = null;
  private payloads = new Map<number, Readonly<OverlayPayload>>();
  accept(incoming: ArenaLive, previous: ArenaLive | null): ArenaLive {
    const next = acceptLive(incoming, previous);
    if (next.game_id !== this.game) {
      this.payloads.clear();
      this.game = next.game_id;
    }
    const overlays =
      next.timeline?.clips.filter((clip) => clip.track === "overlay") ?? [];
    if (
      !overlays.every((clip) => {
        const prior = this.payloads.get(clip.event_seq);
        return !prior || canonical(prior) === canonical(clip.payload);
      })
    )
      throw new ArenaError("已知牌局事实发生矛盾，画面已保留，请核对服务");
    overlays.forEach((clip) => this.payloads.set(clip.event_seq, clip.payload));
    return next;
  }
}
