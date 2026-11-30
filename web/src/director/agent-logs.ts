/** Private read model, deliberately independent of the frozen game/WS wire. */
export interface AgentLog {
  id: number;
  seq: number;
  phase: "bid" | "play";
  kind: string;
  turn_id: number;
  seat: number;
  physical_seat?: number;
  engine_seat?: number;
  decision_id?: number;
  agent_id: string;
  model_id: string | null;
  ts: string;
  latency_ms: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  cost_usd: number | null;
  request: { system: unknown; prompt: unknown; messages: unknown[]; tools: unknown[]; raw: unknown };
  response: { text: unknown; tool_calls: { name: unknown; arguments: unknown }[]; raw: unknown };
  error: { summary: string; details: unknown } | null;
}
export interface LogFilters { seat: string; phase: string; onlyErrors: boolean }
export interface AgentLogPage { items: AgentLog[]; next_after_id: number; has_more: boolean }
export type AgentLogReader = (
  game: string, filters: LogFilters, after: number, signal: AbortSignal,
) => Promise<AgentLogPage>;

function object(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}
function counter(value: unknown): boolean {
  return value === null || (Number.isSafeInteger(value) && (value as number) >= 0);
}
function validLog(value: unknown): value is AgentLog {
  if (!object(value) || !Number.isSafeInteger(value.id) || !Number.isSafeInteger(value.seq)
    || !Number.isSafeInteger(value.turn_id) || ![0, 1, 2].includes(value.seat as number)
    || !["bid", "play"].includes(value.phase as string) || typeof value.agent_id !== "string"
    || typeof value.kind !== "string" || typeof value.ts !== "string" || !Number.isFinite(Date.parse(value.ts))
    || (value.model_id !== null && typeof value.model_id !== "string")
    || !counter(value.latency_ms) || !counter(value.input_tokens) || !counter(value.output_tokens)
    || (value.cost_usd !== null && (typeof value.cost_usd !== "number" || !Number.isFinite(value.cost_usd) || value.cost_usd < 0))
    || !object(value.request) || !object(value.response)) return false;
  return Array.isArray(value.request.messages) && Array.isArray(value.request.tools)
    && Array.isArray(value.response.tool_calls) && value.response.tool_calls.every(object)
    && (value.error === null || (object(value.error) && typeof value.error.summary === "string"));
}
export function decodeAgentLogs(value: unknown, after: number): AgentLogPage {
  if (!object(value) || !Array.isArray(value.items) || !value.items.every(validLog)
    || !Number.isSafeInteger(value.next_after_id) || (value.next_after_id as number) < after
    || typeof value.has_more !== "boolean" || value.items.length > 500
    || value.items.some((item) => item.id <= after || item.id > (value.next_after_id as number))
    || (value.has_more && (value.next_after_id as number) === after))
    throw new Error("Invalid agent log response");
  return value as unknown as AgentLogPage;
}
export function logQuery(filters: LogFilters, after: number): string {
  const query = new URLSearchParams({ after_id: String(after), limit: "200" });
  if (filters.seat) query.set("seat", filters.seat);
  if (filters.phase) query.set("phase", filters.phase);
  if (filters.onlyErrors) query.set("only_errors", "true");
  return query.toString();
}
