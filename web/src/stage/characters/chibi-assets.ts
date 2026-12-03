/** Local image identities and geometry metadata; equal-size PNGs are replaceable. */
import deepseek from "../scene/assets/chibi/deepseek.png";
import openai from "../scene/assets/chibi/openai.png";
import claude from "../scene/assets/chibi/claude.png";
import gemini from "../scene/assets/chibi/gemini.png";
import bot from "../scene/assets/chibi/bot.png";
import type { SeatPresentation } from "../../shared/types";
import type { Immutable } from "../../timeline/state";

export const CHIBIS = ["deepseek", "openai", "claude", "gemini", "bot"] as const;
export type ChibiKind = typeof CHIBIS[number];
export const CHIBI_ASSETS = {
  deepseek: { url: deepseek, hatY: 2.557, tint: "#82d4ff" },
  openai: { url: openai, hatY: 2.552, tint: "#96ffe3" },
  claude: { url: claude, hatY: 2.526, tint: "#ffd48b" },
  gemini: { url: gemini, hatY: 2.541, tint: "#c3adff" },
  bot: { url: bot, hatY: 2.567, tint: "#8cf5df" },
} as const;
const ALIASES: Readonly<Record<string, ChibiKind>> = {
  deepseek: "deepseek", "deepseek-chat": "deepseek", "deepseek-reasoner": "deepseek",
  "深度求索": "deepseek", "深度求索蓝鲸": "deepseek",
  openai: "openai", gpt: "openai", chatgpt: "openai", "openai-scholar": "openai",
  claude: "claude", anthropic: "claude", "claude-academy": "claude",
  gemini: "gemini", "gemini-twins": "gemini",
  bot: "bot", "local-bot": "bot", "本地bot": "bot", "本地机器人": "bot",
  "本地-bot": "bot", "random-bot": "bot", "greedy-bot": "bot", "faulty-bot": "bot",
};

/** Only exact normalized identities match; prototypes and substrings never do. */
export function chibiFor(seat: Immutable<SeatPresentation>): ChibiKind | null {
  const classic = /^arena-[012]-(deepseek|openai|claude|gemini|greedy_bot|random_bot)$/.exec(seat.agent_id);
  if (classic) return ({ deepseek: "deepseek", openai: "openai", claude: "claude",
    gemini: "gemini", greedy_bot: "bot", random_bot: "bot" } as const)[classic[1] as
      "deepseek" | "openai" | "claude" | "gemini" | "greedy_bot" | "random_bot"];
  for (const value of [seat.character, seat.agent_id, seat.display_name]) {
    const key = value.normalize("NFKC").trim().toLowerCase().replace(/[\s_]+/g, "-");
    if (Object.hasOwn(ALIASES, key)) return ALIASES[key]!;
  }
  return null;
}
