/** Offline examples for tests and the development-only visual preview. */
import type { InspectionApi, Provider } from "../../src/audit/inspection/inspection-api";
import { log } from "../director/agent-log-test-support";
export const exampleProviders: Provider[] = [
  { kind: "deepseek", label: "DeepSeek", protocol: "openai-chat", model_id: "deepseek-flash", base_url: "https://api.deepseek.com", configured: true, suggested_models: ["deepseek-flash"], pricing_mode: "priced" },
  { kind: "openai", label: "Codex / OpenAI", protocol: "openai-responses", model_id: "gpt-6-luna", base_url: "http://127.0.0.1:8080/v1", configured: true, suggested_models: ["gpt-6-luna"], pricing_mode: "unpriced" },
  { kind: "claude", label: "Claude", protocol: "anthropic-messages", model_id: "claude-haiku-5-5", base_url: "https://api.anthropic.com", configured: true, suggested_models: ["claude-haiku-5-5"], pricing_mode: "unpriced" },
  { kind: "gemini", label: "Gemini", protocol: "gemini-content", model_id: "gemini-3.1-flash-lite-preview", base_url: "https://generativelanguage.googleapis.com", configured: false, suggested_models: ["gemini-3.1-flash-lite-preview"], pricing_mode: "unpriced" },
];
export const exampleCalls = [log({ model_id: "deepseek-flash", phase: "play",
  request: { system: null, prompt: null, tools: ["submit_action"], messages: [
    { role: "system", content: "按斗地主规则选择合法出牌。" }, { role: "user", content: "当前手牌：大王、小王、7。" },
  ], raw: { messages: [{ role: "user", content: "DX7" }] } }, response: {
  text: "保留双王，先出 7。", tool_calls: [{ name: "submit_action", arguments: { move: "7" } }],
  raw: { choices: [{ message: { role: "assistant", content: "保留双王，先出 7。", reasoning_content: "手中大王、小王是绝对控制牌，先用单张 7 试探对手。", tool_calls: [{ name: "submit_action", arguments: { move: "7" } }] } }] } },
}), log({ id: 2, seat: 1, physical_seat: 1, model_id: "claude-haiku-5-5", phase: "play", turn_id: 12,
  error: { summary: "API 请求超时，当前对局已暂停；请检查接口连接后重开。", details: { code: "request_timeout", step: "submit_action" } },
  response: { text: null, tool_calls: [], raw: { thinking: "需要先检查对手的剩余牌数。", reason: "请求等待超出时限" } } }),
  log({ id: 3, seat: 2, model_id: "gemini-3.1-flash-lite-preview", phase: "bid" }),
];
export function offlineInspection(): InspectionApi {
  return {
    providers: async () => structuredClone(exampleProviders),
    saveProviders: async () => { throw new Error("视觉样本禁止写入服务"); },
    games: async () => [{ game_id: "visual-sample", track_id: "classic", status: "error", started_at: "2026-12-02T03:09:00Z", finished_at: null, call_count: 3, error_count: 1, models: exampleProviders.map((p) => p.model_id) },
      { game_id: "previous-game", track_id: "classic", status: "finished", started_at: null, finished_at: null, call_count: 0, error_count: 0, models: [] }],
    calls: async (_game, after) => ({ items: after === 0 ? structuredClone(exampleCalls) : [], next_after_id: Math.max(after, 3), has_more: false }),
  };
}
