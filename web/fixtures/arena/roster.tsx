/** An isolated visual fixture: all data is synthetic and no API can open a game. */
import { useState } from "react";
import { createRoot } from "react-dom/client";
import { SetupControls } from "../../src/controls/arena/SetupControls";
import { ShowmatchControls } from "../../src/controls/showmatch/ShowmatchControls";
import { ArenaController, type ArenaSnapshot } from "../../src/arena/session/controller";
import { ShowmatchController, type ShowmatchSnapshot } from "../../src/showmatch/session/controller";
import type { ArenaApi, ArenaStatus, Players } from "../../src/arena/session/types";
import type { ShowmatchApi } from "../../src/api/showmatch/api";
import { CHIBIS, CHIBI_ASSETS } from "../../src/stage/characters/chibi-assets";
import { AgentLogPanel } from "../../src/audit/agent-logs/AgentLogPanel";
import { log, page } from "../../tests/director/agent-log-test-support";
import "../../src/controls/arena/arena.css";

const CONFIG: ArenaStatus = {
  enabled: true, deepseek_configured: true,
  configured_players: ["deepseek", "openai", "claude", "gemini", "greedy_bot", "random_bot"],
  model_id: "deepseek-flash", active_game_id: null, status: "idle",
  players: ["openai", "claude", "gemini"], calls: 0, cost_usd: null,
  spent_usd: null, reserved_usd: "0", game_cap_usd: "0.50", total_cap_usd: "2.00",
  spending_blocked: false, budget_limit_enabled: false, error: null,
};
async function forbidden(): Promise<never> { throw new Error("离线检查不创建对局"); }
const arenaApi: ArenaApi = { status: async () => CONFIG, live: forbidden,
  create: forbidden, budget: forbidden, reconcile: forbidden, control: forbidden };
const showApi: ShowmatchApi = { status: async () => ({ enabled: true, active: null }),
  config: async () => CONFIG, live: forbidden, create: forbidden, budget: forbidden,
  reconcile: forbidden, control: forbidden };
const classic = new ArenaController(arenaApi);
const happy = new ShowmatchController(showApi);
const MODELS = ["gpt-6-luna", "claude-haiku-5-5", "gemini-3.1-flash-lite-preview"];
const reader = async () => page(MODELS.map((model, index) => log({
  id: index + 1, seat: index, physical_seat: index, model_id: model,
  agent_id: ["openai", "claude", "gemini"][index]!, cost_usd: null,
  input_tokens: 20, output_tokens: 2,
  response: { text: "离线工具响应", tool_calls: [{ name: "submit_bid", arguments: { action: "call" } }],
    raw: { accounting: { complete: false, exact_cost_usd: null,
      usd_per_million: null, reason: "unpriced_gateway" } } },
})));

function Fixture() {
  const [players, setPlayers] = useState<Players>(["openai", "claude", "gemini"]);
  const [limited, setLimited] = useState(false);
  const status = { ...CONFIG, budget_limit_enabled: limited };
  const snapshot: ArenaSnapshot = { status, live: null, game: null,
    connection: "ready", busy: false, uncertainCreate: false, error: "" };
  const show: ShowmatchSnapshot = { config: status, service: { enabled: true, active: null },
    live: null, game: null, connection: "ready", busy: false, uncertain: false, error: "" };
  return <main style={{ maxWidth: 1200, margin: "auto", padding: 24, color: "#eef5ff" }}>
    <h1>Item96 离线检查 · 合成数据 · 无上游调用</h1>
    <button onClick={() => setLimited(!limited)}>预算限制：{limited ? "已开启" : "已关闭"}</button>
    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 24 }}>
      <SetupControls players={players} change={setPlayers} snapshot={snapshot} controller={classic} />
      <ShowmatchControls snapshot={show} controller={happy} />
    </div>
    <section aria-label="现有五张立绘" style={{ display: "flex", gap: 16 }}>
      {CHIBIS.map((kind) => <figure key={kind}><img width={110} height={110}
        style={{ objectFit: "contain" }} src={CHIBI_ASSETS[kind].url} alt={kind} />
        <figcaption>{kind}</figcaption></figure>)}
    </section>
    <AgentLogPanel game="showmatch-item96-offline" reader={reader} />
  </main>;
}
document.body.style.background = "#111927";
createRoot(document.getElementById("root")!).render(<Fixture />);
