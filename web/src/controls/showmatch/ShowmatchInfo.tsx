/** Real-time service metadata is labelled separately from the selected picture. */
import type { ShowmatchLive } from "../../shared/types";
import type { ShowmatchSnapshot } from "../../showmatch/session/controller";
import type { ShowmatchController } from "../../showmatch/session/controller";
import { BudgetSettings } from "../arena/BudgetSettings";
import { SpendingLockNotice } from "../arena/SpendingLock";
import { usd } from "../arena/SessionInfo";
export const SHOW_STATUS = {
  running: "对局进行中", paused: "对局已暂停", finished: "本局已结束",
  stopped: "本场已停止", error: "服务异常", history_readonly: "历史只读",
};
export function ShowmatchThinking({ live }: { live: ShowmatchLive | null }) {
  const seat = live?.thinking_physical_seat;
  if (seat === null || seat === undefined || live?.status !== "running") return null;
  return <p>{live.roster[seat].display_name} · 等待选手行动</p>;
}
export function ShowmatchInfo({ snapshot, controller }: {
  snapshot: ShowmatchSnapshot; controller?: ShowmatchController;
}) {
  const live = snapshot.live;
  const config = snapshot.config;
  let status = "尚未开局";
  if (snapshot.service?.active) status = SHOW_STATUS[snapshot.service.active.status];
  const limited = config?.budget_limit_enabled ?? live?.budget_limit_enabled ?? true;
  const blocked = limited && (config?.spending_blocked || live?.spending_blocked
    || config?.spent_usd === null || live?.spent_usd === null);
  let message = snapshot.error;
  if (snapshot.controlError) message = snapshot.controlError;
  else if (snapshot.connection === "failed") message = "叫抢服务连接失败，请点击重新核对连接";
  else if (blocked && config?.error?.includes("未定价")) message = config.error;
  else if (blocked) message = "共享账本待核销，请点击下方按钮停止挂起对局并解封，然后开始新一局";
  else if (message.includes("Showmatch"))
    message = "本场已异常中止，请停止本场后开始新一局；若连接中断可重新核对连接";
  return <section className="showmatch-info" aria-label="实时服务信息">
    <h2>实时服务 · {status}</h2>
    <p role="status">{message}</p>
    <ShowmatchThinking live={live} />
    {live && <p>模型调用 {live.calls} 次 · 本局费用 {usd(live.cost_usd)}
      <br />共享预留 {usd(live.reserved_usd)} · 已支出 {usd(live.spent_usd)}</p>}
    {live && <p>本局选手：{live.roster.map((seat) =>
      `${seat.display_name} · ${seat.model_id ?? "本地 Bot"}`).join(" / ")}</p>}
    {config && <p>DeepSeek 服务模型：{config.model_id}</p>}
    <p>每席可独立选择模型或本地 Bot；上方选手设置用于下一局。</p>
    {config && limited && <p>每局上限 ${config.game_cap_usd}
      · 总上限 ${config.total_cap_usd}</p>}
    {controller && <BudgetSettings status={config} save={controller.saveBudget}
      disabled={snapshot.busy || snapshot.connection !== "ready"} />}
    {blocked && controller && config && <SpendingLockNotice status={config}
      available={snapshot.connection === "ready" && !snapshot.busy && !snapshot.uncertain}
      recover={controller.reconcile} label="保守核销并解封" automaticStop />}
  </section>;
}
