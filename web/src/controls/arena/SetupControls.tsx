import { RoleSettings, useRolePlan } from "../settings/RoleSettings";
import { HappyDock } from "../../table/happy/HappyLayout";
/** Three seats and two understandable presets; settings apply to the next game. */
import type { ArenaController, ArenaSnapshot } from "../../arena/session/controller";
import { ALL_DEEPSEEK, MIXED, SEAT_NAMES, type Players, type SeatKind } from "../../arena/session/types";
import { ROSTER, isConfigured, isGateway, isModel } from "../settings/roster";
import { useModelLabel } from "../settings/ProviderSettings";

const choices: { value: SeatKind; label: string }[] = [
  ...Object.entries(ROSTER).map(([value, label]) => ({ value: value as SeatKind, label })),
];
function ChoiceOptions({ snapshot }: { snapshot: ArenaSnapshot }) {
  const modelLabel = useModelLabel();
  return (
    <>
      {choices.map(({ value }) => (
        <option key={value} value={value} disabled={!isConfigured(snapshot.status, value)}>
          {modelLabel(value)}
        </option>
      ))}
    </>
  );
}
function Seats({
  players,
  change,
  snapshot,
}: {
  players: Players;
  change(players: Players): void;
  snapshot: ArenaSnapshot;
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
            <ChoiceOptions snapshot={snapshot} />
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
    players.every((kind) => isConfigured(status, kind)) &&
    (!players.some(isModel) || status.budget_limit_enabled === false ||
      (!status.spending_blocked && !players.some(isGateway)))
  );
}
interface SetupProps {
  players: Players;
  change(players: Players): void;
  snapshot: ArenaSnapshot;
  controller: ArenaController;
}
export function SetupControls({ players, change, snapshot, controller }: SetupProps) {
  const plan = useRolePlan(players, change);
  const needsModel =
    players.some((kind) => !isConfigured(snapshot.status, kind));
  let help = "选手设置仅用于下一局。";
  let startLabel = "开始新一局";
  if (needsModel) help = "所选模型尚未由服务配置，可选择本地策略选手。";
  if (players.some(isGateway) && snapshot.status?.budget_limit_enabled !== false)
    help = "网关模型价格未知，需要先明确关闭预算限制才可开始。";
  if (snapshot.status?.spending_blocked && snapshot.status.budget_limit_enabled !== false)
    help = "付费模型因未结预留安全锁定；可直接选择三席本地 Bot，或停止本局后保守核销解封。";
  if (snapshot.status?.spending_blocked && snapshot.status.error?.includes("未定价"))
    help = "存在未定价历史，费用未知；预算已开启并封锁付费选手，普通核销不能清除。";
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
      <Seats players={players} change={change} snapshot={snapshot} />
      <RoleSettings plan={plan} />
      <HappyDock><button
        className="arena-start happy-start"
        disabled={!canStart(snapshot, players) || !plan.valid}
        onClick={() => {
          void controller.create(players, plan.roles);
        }}
      >
        {startLabel}
        <span aria-hidden="true">↗</span>
      </button></HappyDock>
      <p className="arena-help">{help}</p>
    </section>
  );
}
