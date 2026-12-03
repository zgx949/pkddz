/** Arena-only reconstruction of concrete cards at the evaluated show snapshot. */
import type { SeatIndex } from "../../shared/types";
import { matchesHand, validCardIds } from "../../table/cards/card-model";
import type { HudFacts } from "../../table/overlay/hud-facts";
import type { ArenaPlaybackState } from "./playback";
import type { ArenaLive } from "../session/types";
interface Played {
  seq: number; seat: SeatIndex; ids: number[]; text: string; kind: string;
  mainRank: number; length: number;
}
type SeatCards = Record<"0" | "1" | "2", number[]>;
function object(value: unknown): Record<string, unknown> | null {
  if (value === null || typeof value !== "object" || Array.isArray(value)) return null;
  return value as Record<string, unknown>;
}
function parsePlayed(value: Record<string, unknown>): Played | null {
  const payload = object(value.payload);
  const move = object(payload?.move);
  const ids = payload?.card_ids;
  const seat = payload?.seat;
  if (!payload || !move || !Array.isArray(ids) || !validCardIds(ids)) return null;
  if (seat !== 0 && seat !== 1 && seat !== 2) return null;
  if (!Number.isInteger(value.seq) || Number(value.seq) < 0) return null;
  if (typeof move.text !== "string" || typeof move.kind !== "string") return null;
  if (typeof move.main_rank !== "number" || typeof move.length !== "number") {
    return null;
  }
  let text = move.text;
  if (move.kind === "pass") {
    if (ids.length !== 0 || text !== "PASS") return null;
    text = "";
  }
  if (!matchesHand(ids, text)) return null;
  return { seq: Number(value.seq), seat, ids: [...ids], text, kind: move.kind,
    mainRank: move.main_rank, length: move.length };
}
function actions(live: ArenaLive): Played[] | null {
  const output: Played[] = [];
  for (const event of live.state.history) {
    if (event.type !== "ActionPlayed") continue;
    const parsed = parsePlayed(event);
    if (!parsed || event.game_id !== live.game_id || parsed.seq > live.seq) return null;
    output.push(parsed);
  }
  if (new Set(output.map((event) => event.seq)).size !== output.length) return null;
  return output.sort((a, b) => a.seq - b.seq);
}
function copyHands(live: ArenaLive): SeatCards | null {
  const hands = live.state.hands;
  if (!hands || !hands["0"] || !hands["1"] || !hands["2"]) return null;
  const all = Object.values(hands).flat();
  if (!validCardIds(all)) return null;
  return { "0": [...hands["0"]], "1": [...hands["1"]], "2": [...hands["2"]] };
}
function rewindHands(live: ArenaLive, played: Played[], seq: number): SeatCards | null {
  const hands = copyHands(live);
  if (!hands) return null;
  for (const event of played.filter((item) => item.seq > seq).reverse()) {
    hands[String(event.seat) as "0" | "1" | "2"].push(...event.ids);
  }
  if (!validCardIds(Object.values(hands).flat())) return null;
  return hands;
}
function pendingIds(played: Played[], view: ArenaPlaybackState, seq: number) {
  const last = view.state?.overlay.last_move;
  if (!last) return null;
  const eligible = played.filter((event) => event.seq <= seq);
  // The latest action source wins; never search for a convenient rank match.
  const source = eligible.filter((event) => event.kind !== "pass").at(-1);
  if (!source || source.seat !== last.seat || source.kind !== last.move.kind) {
    return null;
  }
  if (source.mainRank !== last.move.main_rank || source.length !== last.move.length) {
    return null;
  }
  if (!matchesHand(source.ids, last.move.text)) return null;
  const trailingPasses = eligible.filter((event) => event.seq > source.seq);
  if (trailingPasses.length > 1) return null;
  return [...source.ids];
}
function concreteFacts(view: ArenaPlaybackState, live: ArenaLive): HudFacts | null {
  const state = view.state;
  const clip = view.timeline?.clips.find((item) => item.id === state?.overlayClipId);
  if (!state || !clip || clip.track !== "overlay" || clip.event_seq > live.seq) {
    return null;
  }
  const played = actions(live);
  if (!played) return null;
  const hands = rewindHands(live, played, clip.event_seq);
  if (!hands || !Object.entries(hands).every(([seat, ids]) =>
    matchesHand(ids, state.overlay.hands[seat as "0" | "1" | "2"]))) return null;
  const lastIds = pendingIds(played, view, clip.event_seq);
  if (state.overlay.last_move && !lastIds) return null;
  // Concrete evidence must account for the entire deck, not merely similar ranks.
  const previous = played.filter((event) => event.seq <= clip.event_seq);
  const all = Object.values(hands).flat()
    .concat(previous.flatMap((event) => event.ids));
  if (all.length !== 54 || !validCardIds(all)) return null;
  return { cardIdsBySeat: hands, lastMoveCardIds: lastIds };
}
export function buildHudFacts(
  view: ArenaPlaybackState, live: ArenaLive | null,
): HudFacts {
  const fallback: HudFacts = { modeLabel: "正式赛 · 固定分 ±2/±1" };
  if (!view.state || !view.timeline || !live) return fallback;
  if (view.timeline.game_id !== live.game_id || live.state.game_id !== live.game_id) {
    return fallback;
  }
  const concrete = concreteFacts(view, live);
  let bottomCards: readonly number[] | null = null;
  if (view.state.overlay.status !== "CREATED"
    && live.state.bottom_cards.length === 3 && validCardIds(live.state.bottom_cards)) {
    bottomCards = [...live.state.bottom_cards];
  }
  return { ...fallback, ...concrete, bottomCards };
}
