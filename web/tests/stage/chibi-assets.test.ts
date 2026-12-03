/** Exact identities never authorize a model connection or a prototype property. */
import { describe, expect, it } from "vitest";
import { chibiFor } from "../../src/stage/characters/chibi-assets";
import { sceneTimeline } from "./test-support";

function identity(value: string) {
  return { ...sceneTimeline().seats[0], character: value,
    agent_id: "unrecognized", display_name: "unrecognized" };
}

describe("exact chibi aliases", () => {
  it.each([
    ["DeepSeek", "deepseek"], ["deepseek-chat", "deepseek"],
    ["deepseek-reasoner", "deepseek"], ["深度求索", "deepseek"],
    ["ＧＰＴ", "openai"], ["ChatGPT", "openai"], ["openai", "openai"],
    ["Anthropic", "claude"], ["Claude", "claude"],
    ["Gemini Twins", "gemini"], ["GEMINI_TWINS", "gemini"],
    ["Greedy\tBot", "bot"], ["Greedy\nBot", "bot"],
    ["Greedy\u00a0Bot", "bot"], ["greedy__bot", "bot"],
    ["  GREEDY   BOT \t", "bot"], ["本地 BOT", "bot"],
    ["random-bot", "bot"], ["faulty-bot", "bot"],
  ])("maps %j to %s", (name, kind) => {
    expect(chibiFor(identity(name))).toBe(kind);
  });
  it.each([
    "constructor", "prototype", "__proto__", "toString", "notdeepseek",
    "deepseek-fake", "mydeepseek", "botnet", "arena-0-deepseek", "gpt-unknown",
  ])("rejects %s without substring or prototype matches", (name) => {
    expect(chibiFor(identity(name))).toBeNull();
  });
  it("uses exact character, then agent id, then display name", () => {
    expect(chibiFor({ ...identity("claude"), agent_id: "gemini",
      display_name: "DeepSeek" })).toBe("claude");
    expect(chibiFor({ ...identity("unknown"), agent_id: "gemini",
      display_name: "DeepSeek" })).toBe("gemini");
    expect(chibiFor({ ...identity("arena-0-deepseek"),
      display_name: "DeepSeek" })).toBe("deepseek");
  });
});
