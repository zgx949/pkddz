/** Honest connection, model, metering and current thinking; no provider secrets. */
import { useEffect, useState } from "react";
import type { StageState } from "../../timeline/state";
import type { ArenaController, ArenaSnapshot } from "../../arena/session/controller";
import { SEAT_NAMES, type ArenaLive } from "../../arena/session/types";
import { SpendingLock } from "./SpendingLock";
import { BudgetSettings } from "./BudgetSettings";
import { ROSTER, isModel } from "../settings/roster";

export function usd(value: string | null | undefined): string {
  if (value == null) return "未知";
  return `$${value}`;
}
export function Thinking({ live }: { live: ArenaLive | null }) {
  const [seconds, setSeconds] = useState(0);
  const seat = live?.thinking_seat;
  const running = live?.status === "running" && seat != null;
  useEffect(() => {
    setSeconds(0);
    if (!running) return;
    const started = performance.now();
    const handle = setInterval(
      () => setSeconds((performance.now() - started) / 1000),
      100,
    );
    return () => clearInterval(handle);
  }, [live?.game_id, live?.state.turn_id, seat, running]);
  let message = "等待下一步行动";
  if (running && seat != null)
    message = `${SEAT_NAMES[seat]}正在思考 · ${seconds.toFixed(1)} 秒`;
  return (
    <p className="arena-thinking" role="status">
      {message}
    </p>
  );
}
function RecentMove({ state }: { state: StageState | null }) {
  const last = state?.overlay.last_move;
  let move = "尚无出牌";
  if (last) move = `${SEAT_NAMES[last.seat]} · ${last.move.text}`;
  return (
    <div className="arena-recent">
      <span>最近出牌 · 当前画面</span>
      <strong>{move}</strong>
      {state?.subtitles.length !== 0 && (
        <p>{state?.subtitles.map(({ clip }) => clip.payload.text).join(" / ")}</p>
      )}
    </div>
  );
}
function Metering({ snapshot }: { snapshot: ArenaSnapshot }) {
  const { status, live } = snapshot;
  let cost = status?.cost_usd;
  if (live) cost = live.cost_usd;
  return (
    <div className="arena-metering">
      <dl>
        <div>
          <dt>模型调用</dt>
          <dd>{live?.calls ?? status?.calls ?? "—"} 次</dd>
        </div>
        <div>
          <dt>本局费用</dt>
          <dd>{usd(cost)}</dd>
        </div>
      </dl>
      {status?.budget_limit_enabled !== false && <p>
        服务硬上限 <strong>单局 {usd(status?.game_cap_usd)}</strong>
        <strong>总计 {usd(status?.total_cap_usd)}</strong>
      </p>}
      <p>
        总费用 {usd(status?.spent_usd)} · 已预留 {usd(status?.reserved_usd)}
      </p>
    </div>
  );
}
interface SessionProps {
  snapshot: ArenaSnapshot;
  controller: ArenaController;
  state: StageState | null;
}
function ConnectionStatus({ snapshot, controller }: Omit<SessionProps, "state">) {
  const { status, connection } = snapshot;
  const labels = {
    checking: "正在连接对局服务",
    ready: "对局服务已就绪",
    disabled: "对局服务尚未启用",
    failed: "对局服务连接失败",
  };
  let configured = "尚未配置";
  if (status?.deepseek_configured || status?.configured_players?.some(isModel))
    configured = "服务已配置";
  const uncertain = snapshot.uncertainCreate || snapshot.error.includes("结果不确定");
  const reconcile = uncertain || Boolean(snapshot.error);
  let reconnectLabel = "重新连接";
  if (reconcile) reconnectLabel = "核对操作结果";
  return (
    <>
      <div className="arena-connection" data-connection={connection}>
        <span aria-hidden="true" />
        {labels[connection]}
        {(connection !== "ready" || reconcile) && (
          <button onClick={controller.reconnect} disabled={snapshot.busy}>
            {reconnectLabel}
          </button>
        )}
      </div>
      <p className="arena-model">
        DeepSeek 服务模型：{status?.model_id || "尚未提供"}
        <span>{configured}</span>
      </p>
      {status?.active_game_id && <p>
        本局选手：{status.players.map((kind) => ROSTER[kind]).join(" / ")}
      </p>}
      <p>每席可独立选择模型或本地 Bot；上方选手设置用于下一局。</p>
    </>
  );
}
export function SessionInfo({ snapshot, controller, state }: SessionProps) {
  const error = snapshot.error || snapshot.live?.error || snapshot.status?.error;
  let thinking = null;
  if (snapshot.connection === "ready") thinking = snapshot.live;
  return (
    <section
      className="arena-session"
      aria-label="实时对局信息"
      data-error={Boolean(error)}
    >
      <ConnectionStatus snapshot={snapshot} controller={controller} />
      <SpendingLock snapshot={snapshot} controller={controller} />
      {error && (
        <p className="arena-error" role="alert">
          {error}
        </p>
      )}
      <Metering snapshot={snapshot} />
      <BudgetSettings status={snapshot.status} save={controller.saveBudget}
        disabled={snapshot.busy || snapshot.connection !== "ready"} />
      {!error && (
        <>
          <Thinking live={thinking} />
          <RecentMove state={state} />
        </>
      )}
    </section>
  );
}
