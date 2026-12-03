/** Explicit conservative accounting consent; never discard unknown spending. */
import type { ArenaController, ArenaSnapshot } from "../../arena/session/controller";
import { SPENDING_BLOCKED, type ArenaStatus } from "../../arena/session/types";

export function SpendingLock({ snapshot, controller }: {
  snapshot: ArenaSnapshot;
  controller: ArenaController;
}) {
  const status = snapshot.status;
  if (!status?.spending_blocked || status.budget_limit_enabled === false) return null;
  const active = ["running", "paused", "error"].includes(status.status);
  const available = snapshot.connection === "ready" && !snapshot.busy
    && !snapshot.uncertainCreate && !active;
  return <SpendingLockNotice status={status} available={available}
    recover={controller.reconcile} />;
}
export function SpendingLockNotice({ status, available, recover,
  label = "保守核销预留并解封 DeepSeek", automaticStop = false }: {
  status: Pick<ArenaStatus, "reserved_usd" | "total_cap_usd"> & Partial<Pick<ArenaStatus, "error">>;
  available: boolean; recover(): Promise<void>; label?: string; automaticStop?: boolean;
}) {
  if (status.error?.includes("未定价")) return <div className="arena-spending-lock" role="status">
    <p>存在未定价网关历史，费用未知；预算保护已开启，付费选手已封锁。</p>
    <p>普通保守核销无法清除这类记录。可关闭预算继续测试，或由主人配置新账本。</p>
  </div>;
  let guidance = "可直接选择三席本地 Bot。核销前请先停止当前对局。";
  if (automaticStop) guidance = "将先停止当前异常或挂起对局，确认请求已结束后再核销。";
  return (
    <div className="arena-spending-lock" role="status">
      <p>{SPENDING_BLOCKED}</p>
      <p>{guidance}</p>
      <p>
        将按最坏预留额 ${status.reserved_usd} 保守计入已花后解封，
        不重置总上限 ${status.total_cap_usd}。解封后请开始新局。
      </p>
      <button disabled={!available} onClick={() => { void recover(); }}>
        {label}
      </button>
    </div>
  );
}
