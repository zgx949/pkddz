/** Arena-only service boundary; shared referee and show contracts stay unchanged. */
import type { RefereeView, SeatIndex, Timeline, ShowmatchSeatKind, ShowmatchRoles } from "../../shared/types";
import type { DramaCue } from "../../table/drama/drama";

export type SeatKind = ShowmatchSeatKind;
export type Players = [SeatKind, SeatKind, SeatKind];
export type GameStatus =
  "idle" | "running" | "paused" | "finished" | "stopped" | "error";
export type Control = "pause" | "resume" | "stop";
export interface BudgetInput {
  game_cap_usd?: string; total_cap_usd?: string; budget_limit_enabled?: boolean;
}
export interface ArenaStatus {
  enabled: boolean;
  deepseek_configured: boolean;
  configured_players?: readonly SeatKind[];
  model_id: string;
  active_game_id: string | null;
  status: GameStatus;
  players: Players;
  calls: number;
  cost_usd: string | null;
  reserved_usd: string;
  game_cap_usd: string;
  total_cap_usd: string;
  spent_usd: string | null;
  readonly spending_blocked: boolean;
  readonly budget_limit_enabled: boolean;
  error: string | null;
}
export interface ArenaLive {
  drama_cues?: readonly DramaCue[];
  role_labels?: readonly { display_name: string; voice_profile: string }[] | null;
  game_id: string;
  status: GameStatus;
  state: RefereeView;
  timeline: Timeline | null;
  seq: number;
  calls: number;
  cost_usd: string | null;
  error: string | null;
  thinking_seat: SeatIndex | null;
}
export interface ArenaApi {
  status(signal: AbortSignal): Promise<ArenaStatus>;
  live(game: string, signal: AbortSignal): Promise<ArenaLive>;
  create(players: Players, signal: AbortSignal, roles?: ShowmatchRoles): Promise<ArenaStatus>;
  control(game: string, action: Control, signal: AbortSignal): Promise<ArenaStatus>;
  reconcile(signal: AbortSignal): Promise<ArenaStatus>;
  budget(input: BudgetInput, signal: AbortSignal): Promise<ArenaStatus>;
}
export const SPENDING_BLOCKED =
  "存在中断未结预留，付费模型已自动安全锁定（未超出总预算）";
export const MIXED = ["deepseek", "greedy_bot", "greedy_bot"] as const;
export const ALL_DEEPSEEK = ["deepseek", "deepseek", "deepseek"] as const;
export const SEAT_NAMES = ["地主", "农民甲", "农民乙"] as const;
export const STATUS_NAMES: Record<GameStatus, string> = {
  idle: "尚未开局",
  running: "对局进行中",
  paused: "对局已暂停",
  finished: "本局已结束",
  stopped: "已手动停止",
  error: "对局出错",
};
