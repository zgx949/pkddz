/** Explicit conservative accounting consent; never discard unknown spending. */
import type { ArenaController, ArenaSnapshot } from "./controller";
import { SPENDING_BLOCKED } from "./types";

export function SpendingLock({ snapshot, controller }: {
  snapshot: ArenaSnapshot;
  controller: ArenaController;
}) {
  const status = snapshot.status;
  if (!status?.spending_blocked) return null;
  const active = ["running", "paused", "error"].includes(status.status);
  const available = snapshot.connection === "ready" && !snapshot.busy
    && !snapshot.uncertainCreate && !active;
  return (
    <div className="arena-spending-lock" role="status">
      <p>{SPENDING_BLOCKED}</p>
      <p>可直接选择三席本地 Bot。核销前请先停止当前对局。</p>
      <p>
        将按最坏预留额 ${status.reserved_usd} 保守计入已花后解封，
        不重置总上限 ${status.total_cap_usd}。解封后请开始新局。
      </p>
      <button disabled={!available} onClick={() => { void controller.reconcile(); }}>
        保守核销预留并解封 DeepSeek
      </button>
    </div>
  );
}
