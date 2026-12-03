/** Server-confirmed model availability and the approved portrait identities. */
import type { ArenaStatus, SeatKind } from "../../arena/session/types";

export const ROSTER: Record<SeatKind, string> = {
  deepseek: "DeepSeek", openai: "Codex / OpenAI", claude: "Claude", gemini: "Gemini",
  greedy_bot: "greedy · 贪心策略", random_bot: "random · 随机策略",
};
export function isGateway(kind: SeatKind): boolean {
  return ["openai", "claude", "gemini"].includes(kind);
}
export function isModel(kind: SeatKind): boolean {
  return kind === "deepseek" || isGateway(kind);
}
export function isConfigured(status: ArenaStatus | null | undefined, kind: SeatKind): boolean {
  if (!isModel(kind)) return true;
  if (status?.configured_players) return status.configured_players.includes(kind);
  return kind === "deepseek" && status?.deepseek_configured === true;
}
