/** Decode untrusted Arena JSON without extending the frozen referee contract. */
import Ajv2020 from "ajv/dist/2020.js";
import schema from "../../shared/contracts.schema.json";
import type { RefereeView } from "../../shared/types";
import { isFiniteJson } from "../../table/frame/json-data";
import type { ArenaLive, ArenaStatus, GameStatus, Players } from "./types";
import { isGameId } from "./game-id";
import { validDramaCues } from "../../table/drama/drama";

const ajv = new Ajv2020({ strict: false, strictNumbers: true, ownProperties: true });
ajv.addSchema(schema, "arena-public");
const referee = ajv.compile<RefereeView>({ $ref: "arena-public#/$defs/RefereeView" });
const statuses = ["idle", "running", "paused", "finished", "stopped", "error"];
const kinds = ["deepseek", "openai", "claude", "gemini", "greedy_bot", "random_bot"];
const moneyPattern = /^(0|[1-9]\d*)(\.\d+)?([eE][+-]?\d+)?$/;

export class ArenaError extends Error {
  constructor(
    message: string,
    readonly code = 0,
    readonly outcome: "unknown" | "rejected" = "unknown",
  ) {
    super(message);
  }
}
function row(value: unknown): Record<string, unknown> {
  if (
    !isFiniteJson(value) ||
    value === null ||
    typeof value !== "object" ||
    Array.isArray(value)
  )
    throw new ArenaError("服务响应格式不正确");
  return value as Record<string, unknown>;
}
function nullableText(value: unknown): boolean {
  return value === null || typeof value === "string";
}
function money(value: unknown): boolean {
  return typeof value === "string" && moneyPattern.test(value);
}
function nullableMoney(value: unknown): boolean {
  return value === null || money(value);
}
function count(value: unknown): boolean {
  return Number.isSafeInteger(value) && Number(value) >= 0;
}
function gameStatus(value: unknown): value is GameStatus {
  return typeof value === "string" && statuses.includes(value);
}
export function isPlayers(value: unknown): value is Players {
  return (
    Array.isArray(value) &&
    value.length === 3 &&
    value.every((kind) => typeof kind === "string" && kinds.includes(kind))
  );
}
export function decodeStatus(value: unknown): ArenaStatus {
  const data = row(value);
  if (
    typeof data.enabled !== "boolean" ||
    typeof data.deepseek_configured !== "boolean" ||
    (data.configured_players !== undefined &&
      (!Array.isArray(data.configured_players) ||
        !data.configured_players.every((kind) => typeof kind === "string" && kinds.includes(kind)))) ||
    typeof data.model_id !== "string" ||
    !(data.active_game_id === null || isGameId(data.active_game_id)) ||
    !gameStatus(data.status) ||
    !isPlayers(data.players) ||
    !count(data.calls) ||
    !nullableMoney(data.cost_usd) ||
    !money(data.reserved_usd) ||
    !money(data.game_cap_usd) ||
    !money(data.total_cap_usd) ||
    !nullableMoney(data.spent_usd) ||
    typeof data.spending_blocked !== "boolean" ||
    typeof data.budget_limit_enabled !== "boolean" ||
    !nullableText(data.error)
  )
    throw new ArenaError("对局服务状态格式不正确");
  return data as unknown as ArenaStatus;
}
/** Timeline validation is deferred to the (game,seq,rev) acceptance boundary. */
export function decodeLive(value: unknown, game: string): ArenaLive {
  const data = row(value);
  const thinking = data.thinking_seat;
  if (
    data.game_id !== game ||
    !validDramaCues(data.drama_cues) ||
    !gameStatus(data.status) ||
    !count(data.seq) ||
    !count(data.calls) ||
    !nullableMoney(data.cost_usd) ||
    !nullableText(data.error) ||
    (thinking !== null && thinking !== 0 && thinking !== 1 && thinking !== 2) ||
    !referee(data.state) ||
    data.state.game_id !== game ||
    !(
      data.timeline === null ||
      (typeof data.timeline === "object" && !Array.isArray(data.timeline))
    )
  )
    throw new ArenaError("对局直播响应格式不正确");
  return data as unknown as ArenaLive;
}
