import { RoleSettings, useRolePlan } from "../settings/RoleSettings";
import { HappyDock } from "../../table/happy/HappyLayout";
/** Manual creation and service controls; no bid-action submission capability. */
import { useState } from "react";
import type { ShowmatchPlayers, ShowmatchSeatKind } from "../../shared/types";
import type { ShowmatchController, ShowmatchSnapshot } from "../../showmatch/session/controller";
import { ROSTER, isConfigured, isGateway, isModel } from "../settings/roster";
import { useModelLabel } from "../settings/ProviderSettings";
const SEATS = ["下方席", "左方席", "右方席"];
const OPTIONS: Record<ShowmatchSeatKind, string> = {
  ...ROSTER, greedy_bot: "贪心 Bot", random_bot: "随机 Bot",
};
function canCreate(snapshot: ShowmatchSnapshot, players: ShowmatchPlayers): boolean {
  const active = snapshot.service?.active;
  if (snapshot.connection !== "ready" || snapshot.busy || snapshot.uncertain)
    return false;
  if (active && ["running", "paused", "error"].includes(active.status)) return false;
  if (!players.every((kind) => isConfigured(snapshot.config, kind)))
    return false;
  if (players.some(isModel) && snapshot.config?.budget_limit_enabled !== false
    && (snapshot.config?.spending_blocked || players.some(isGateway))) return false;
  return true;
}
export function ShowmatchControls({ snapshot, controller, players: selected, change }: {
  snapshot: ShowmatchSnapshot; controller: ShowmatchController;
  players?: ShowmatchPlayers; change?: (players: ShowmatchPlayers) => void;
}) {
  const modelLabel = useModelLabel();
  const [localPlayers, setLocalPlayers] = useState<ShowmatchPlayers>([
    "greedy_bot", "greedy_bot", "random_bot",
  ]);
  const players = selected ?? localPlayers;
  const plan = useRolePlan(players, (next) => {
    if (change) change(next); else setLocalPlayers(next);
  });
  function setPlayers(update: (previous: ShowmatchPlayers) => ShowmatchPlayers) {
    const next = update(players);
    if (change) change(next); else setLocalPlayers(next);
  }
  return <section className="showmatch-controls" aria-label="叫抢服务控制">
    <h2>三位选手</h2>
    {SEATS.map((name, index) => <label key={name}>{name}
      <select value={players[index]} disabled={snapshot.busy}
        onChange={(event) => setPlayers((previous) => {
          const next: ShowmatchPlayers = [...previous];
          next[index] = event.target.value as ShowmatchSeatKind;
          return next;
        })}>
        {Object.keys(OPTIONS).map((kind) => <option key={kind} value={kind}
          disabled={!isConfigured(snapshot.config, kind as ShowmatchSeatKind)}>
          {modelLabel(kind as ShowmatchSeatKind)}</option>)}
      </select>
    </label>)}
    <RoleSettings plan={plan} />
    <HappyDock><button className="happy-start" disabled={!canCreate(snapshot, players) || !plan.valid}
      onClick={() => void controller.create({ mode_id: "happy-call-rob/v1", players, roles: plan.roles })}>
      开始新一局</button>
    <ServiceButtons snapshot={snapshot} controller={controller} />
    </HappyDock>
    <button disabled={snapshot.busy} onClick={controller.reconnect}>重新核对连接</button>
    <p>选手自行叫抢，三家不叫将重发；最多三副。</p>
    {players.some(isGateway) && snapshot.config?.budget_limit_enabled !== false &&
      <p>网关模型价格未知，需要先明确关闭预算限制才可开始。</p>}
  </section>;
}
function ServiceButtons({ snapshot, controller }: {
  snapshot: ShowmatchSnapshot; controller: ShowmatchController;
}) {
  const status = snapshot.service?.active?.status;
  const disabled = snapshot.busy || snapshot.uncertain
    || snapshot.connection !== "ready" || status === "history_readonly"
    || snapshot.live?.status === "history_readonly"
    || snapshot.game !== snapshot.service?.active?.game_id;
  return <div className="showmatch-service-buttons">
      <button disabled={disabled || status !== "running"}
        onClick={() => void controller.control("pause")}>暂停对局</button>
      <button disabled={disabled || status !== "paused"}
        onClick={() => void controller.control("resume")}>继续对局</button>
      <button disabled={disabled
        || !["running", "paused", "error"].includes(status ?? "")}
        onClick={() => void controller.control("stop")}>停止本场</button>
    </div>;
}
