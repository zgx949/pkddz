import type { AgentLog, AgentLogPage, LogFilters } from "../../src/audit/agent-logs/agent-logs";
export function log(update: Partial<AgentLog> = {}): AgentLog {
  return {
    id: 1, seq: 1, phase: "bid", kind: "call", turn_id: 1, seat: 0,
    agent_id: "actor-zero", model_id: "offline-model", ts: "2026-11-30T00:00:00Z",
    latency_ms: 123, input_tokens: 100, output_tokens: 20, cost_usd: 0.001,
    request: { system: null, prompt: null, messages: [
      { role: "system", content: "system instruction" },
      { role: "user", content: "please bid" },
      { role: "assistant", content: "check rules" },
      { role: "tool", content: "rules result", name: "get_bid_rules" },
    ], tools: ["submit_bid"], raw: { messages: [{ role: "user", content: "please bid" }] } },
    response: { text: "bid output", tool_calls: [
      { name: "submit_bid", arguments: { action: "call", taunt: "hi", reason: "strong", emotion: "smug" } },
    ], raw: { text: "bid output" } }, error: null, ...update,
  };
}
export const playLog = () => log({ id: 100, seq: 1, phase: "play", seat: 2,
  agent_id: "actor-two", error: { summary: "bad model response", details: { message: "invalid action" } },
  response: { text: "play output", tool_calls: [{ name: "submit_action", arguments: { move: "3333" } }], raw: { text: "play output" } },
});
export function page(items: AgentLog[]): AgentLogPage {
  return { items, next_after_id: Math.max(0, ...items.map((item) => item.id)), has_more: false };
}
export function matching(items: AgentLog[], filters: LogFilters) {
  return items.filter((item) => (!filters.seat || item.seat === Number(filters.seat))
    && (!filters.phase || item.phase === filters.phase) && (!filters.onlyErrors || item.error !== null));
}
