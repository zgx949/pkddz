/** Arena-only service boundary; shared referee and show contracts stay unchanged. */
import Ajv2020 from "ajv/dist/2020.js";
import schema from "../../shared/contracts.schema.json";
import { roleOptions } from "../../shared/contract-samples";
import type { RefereeView, SeatIndex, Timeline, ShowmatchSeatKind, ShowmatchRoles, ShowmatchRoleOptions } from "../../shared/types";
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

export type Roles = ShowmatchRoles;
export const ROLE_INPUT_HELP = "昵称需为 1–16 字，自定义人设需为 1–240 字；不能只含空白，也不能含换行、Tab、控制字符或 < > `。";
export const ROLE_CREATE_ERROR = "角色或开局参数无效，请检查昵称、人设文字和单局设置后重试";
const ajv = new Ajv2020({ strict: false, ownProperties: true });
ajv.addSchema(schema, "role-plan");
const shape = ajv.compile<Roles>({ type: "array", minItems: 3, maxItems: 3,
  items: { $ref: "role-plan#/$defs/ShowmatchSeatRole" } });
export const optionsShape = ajv.compile<ShowmatchRoleOptions>({
  $ref: "role-plan#/$defs/ShowmatchRoleOptions" });
const visible = (text: string) => !/[\p{C}<>`]/u.test(text);
export function validRoles(value: unknown): value is Roles {
  return shape(value) && value.every((role) => {
    // Match the server: reject controls and enforce length on raw text first.
    const style = role.custom_style ?? "";
    return visible(role.display_name) && !!role.display_name.trim()
      && Array.from(role.display_name).length <= roleOptions.max_name_length
      && visible(style) && Array.from(style).length <= roleOptions.max_style_length
      && (role.persona_id === "custom") === !!style.trim();
  });
}
