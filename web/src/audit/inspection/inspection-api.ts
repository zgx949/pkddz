/** Optional same-origin UI extensions. Deliberately outside frozen game schemas. */
import { decodeAgentLogs, type AgentLogPage } from "../agent-logs/agent-logs";
export const PROVIDER_KINDS = ["deepseek", "openai", "claude", "gemini"] as const;
export type ProviderKind = typeof PROVIDER_KINDS[number];
export interface Provider {
  kind: ProviderKind; label: string; protocol: string; model_id: string;
  base_url: string; configured: boolean; suggested_models: string[];
  pricing_mode: "priced" | "unpriced";
}
export interface ProviderInput { kind: ProviderKind; model_id: string; base_url: string; api_key?: string | null }
export interface AuditGame {
  game_id: string; track_id: string; status: string; started_at: string | null;
  finished_at: string | null; call_count: number; error_count: number; models: string[];
}
export class InspectionError extends Error {
  constructor(message: string, public status = 0) { super(message); }
}
export interface InspectionApi {
  providers(signal: AbortSignal): Promise<Provider[]>;
  saveProviders(providers: ProviderInput[], signal: AbortSignal): Promise<Provider[]>;
  games(signal: AbortSignal): Promise<AuditGame[]>;
  calls(game: string, after: number, signal: AbortSignal): Promise<AgentLogPage>;
}
function record(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}
function providers(value: unknown): Provider[] {
  if (!record(value) || !Array.isArray(value.providers) || value.providers.length !== 4
    || new Set(value.providers.map((p) => p?.kind)).size !== 4
    || !value.providers.every((p) => record(p) && PROVIDER_KINDS.includes(p.kind as ProviderKind)
      && [p.label, p.protocol, p.model_id, p.base_url].every((s) => typeof s === "string")
      && typeof p.configured === "boolean" && ["priced", "unpriced"].includes(p.pricing_mode as string)
      && Array.isArray(p.suggested_models) && p.suggested_models.every((s) => typeof s === "string")))
    throw new InspectionError("模型配置响应格式无效，请刷新重试");
  return value.providers as unknown as Provider[];
}
export function validBaseUrl(value: string): boolean {
  try {
    const url = new URL(value);
    return !url.username && !url.password && !url.search && !url.hash
      && (url.protocol === "https:" || (url.protocol === "http:"
        && ["127.0.0.1", "localhost"].includes(url.hostname)));
  } catch { return false; }
}
export function createInspectionApi(fetcher: typeof fetch = (...args) => fetch(...args)): InspectionApi {
  async function request(path: string, signal: AbortSignal, input?: object): Promise<unknown> {
    let response: Response;
    try {
      response = await fetcher(`/api/arena${path}`, { method: input ? "POST" : "GET",
        headers: { "X-Arena-Request": "1", ...(input ? { "Content-Type": "application/json" } : {}) },
        credentials: "same-origin", redirect: "error", cache: "no-store", signal,
        ...(input ? { body: JSON.stringify(input) } : {}) });
    } catch {
      if (signal.aborted) throw new DOMException("Aborted", "AbortError");
      throw new InspectionError("无法连接服务，请刷新重试");
    }
    if (response.status === 404) throw new InspectionError("当前服务版本暂未提供此功能；原有对局仍可正常使用。", 404);
    if (response.status === 422) {
      // Never render validation input values: a server may echo the submitted Key.
      throw new InspectionError("配置校验失败：请检查模型名称、API 地址与 Key 格式；地址须为 HTTPS 或本机 HTTP，不能包含账号密码、查询参数或片段。修改后可重试。", 422);
    }
    if (!response.ok) throw new InspectionError(`请求未完成（${response.status}），请稍后重试`, response.status);
    try { return await response.json(); }
    catch { throw new InspectionError("服务响应不是有效 JSON，请检查服务版本"); }
  }
  return {
    providers: async (signal) => providers(await request("/providers", signal)),
    saveProviders: async (items, signal) => providers(await request("/providers", signal, { providers: items })),
    games: async (signal) => {
      const value = await request("/audit/games?limit=20", signal);
      if (!record(value) || !Array.isArray(value.games) || !value.games.every((g) => record(g)
        && typeof g.game_id === "string" && typeof g.status === "string" && typeof g.track_id === "string"
        && typeof g.call_count === "number" && typeof g.error_count === "number"
        && Array.isArray(g.models) && g.models.every((m) => typeof m === "string")))
        throw new InspectionError("对局列表格式无效，请刷新重试");
      return value.games as unknown as AuditGame[];
    },
    calls: async (game, after, signal) => decodeAgentLogs(await request(
      `/audit/games/${encodeURIComponent(game)}/llm-calls?after_id=${after}&limit=100`, signal), after),
  };
}
export const inspectionApi = createInspectionApi();
