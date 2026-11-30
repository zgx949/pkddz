/** Three seats and two understandable presets; settings apply to the next game. */
import type { ArenaController, ArenaSnapshot } from "./controller";
import { ALL_DEEPSEEK, MIXED, SEAT_NAMES, type Players, type SeatKind } from "./types";

const choices: { value: SeatKind; label: string }[] = [
  { value: "deepseek", label: "DeepSeek" },
  { value: "greedy_bot", label: "greedy · 贪心策略" },
  { value: "random_bot", label: "random · 随机策略" },
];
function ChoiceOptions() {
  return (
    <>
      {choices.map(({ value, label }) => (
        <option key={value} value={value}>
          {label}
        </option>
      ))}
    </>
  );
}
function Seats({
  players,
  change,
}: {
  players: Players;
  change(players: Players): void;
}) {
  function select(index: number, kind: SeatKind) {
    const next: Players = [...players];
    next[index] = kind;
    change(next);
  }
  return (
    <div className="arena-seat-choices">
      {SEAT_NAMES.map((name, index) => (
        <label key={name}>
          <span>
            <b>0{index + 1}</b>
            {name}
          </span>
          <select
            aria-label={`${name}选手`}
            value={players[index]}
            onChange={(event) => select(index, event.target.value as SeatKind)}
          >
            <ChoiceOptions />
          </select>
        </label>
      ))}
    </div>
  );
}
export function canStart(snapshot: ArenaSnapshot, players: Players): boolean {
  const status = snapshot.status;
  return (
    snapshot.connection === "ready" &&
    !snapshot.busy &&
    !snapshot.uncertainCreate &&
    status !== null &&
    status.enabled &&
    !["running", "paused", "error"].includes(status.status) &&
    (!players.includes("deepseek") ||
      (status.deepseek_configured
        && (status.budget_limit_enabled === false || !status.spending_blocked)))
  );
}
interface SetupProps {
  players: Players;
  change(players: Players): void;
  snapshot: ArenaSnapshot;
  controller: ArenaController;
}
export function SetupControls({ players, change, snapshot, controller }: SetupProps) {
  const needsModel =
    players.includes("deepseek") && !snapshot.status?.deepseek_configured;
  let help = "选手设置仅用于下一局。";
  let startLabel = "开始新一局";
  if (needsModel) help = "DeepSeek 尚未由服务配置，可选择本地策略选手。";
  if (snapshot.status?.spending_blocked && snapshot.status.budget_limit_enabled !== false)
    help = "付费模型因未结预留安全锁定；可直接选择三席本地 Bot，或停止本局后保守核销解封。";
  if (snapshot.busy) startLabel = "正在处理…";
  return (
    <section className="arena-setup" aria-labelledby="arena-setup-heading">
      <header>
        <h2 id="arena-setup-heading">选好选手，开一局</h2>
        <span>下一局配置</span>
      </header>
      <div className="arena-presets" role="group" aria-label="选手预设">
        <button onClick={() => change([...MIXED])}>混合对局</button>
        <button onClick={() => change([...ALL_DEEPSEEK])}>全 DeepSeek</button>
      </div>
      <Seats players={players} change={change} />
      <button
        className="arena-start"
        disabled={!canStart(snapshot, players)}
        onClick={() => {
          void controller.create(players);
        }}
      >
        {startLabel}
        <span aria-hidden="true">↗</span>
      </button>
      <p className="arena-help">{help}</p>
    </section>
  );
}
