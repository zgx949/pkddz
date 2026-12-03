/** Shared online caps; explicit idempotent save with bounded, cancellable transport. */
import { useEffect, useRef, useState } from "react";
import type { ArenaStatus, BudgetInput } from "../../arena/session/types";
const PRESETS = [["2", "20"], ["10", "100"], ["50", "500"]] as const;
type SaveBudget = (input: BudgetInput, signal: AbortSignal) => Promise<ArenaStatus>;
function useBudgetSave(save: SaveBudget) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const pending = useRef<AbortController | null>(null);
  useEffect(() => () => pending.current?.abort(), []);
  async function submit(event: React.FormEvent, game: string, total: string) {
    event.preventDefault();
    const gameValue = Number(game), totalValue = Number(total);
    if (!Number.isFinite(gameValue) || !Number.isFinite(totalValue)
      || gameValue < 0.1 || gameValue > 1000 || totalValue < gameValue
      || totalValue > 10000) {
      setMessage("每局须为 $0.10–$1,000，总上限须不少于每局且不超过 $10,000");
      return;
    }
    await update({ game_cap_usd: game.trim(), total_cap_usd: total.trim() });
  }
  async function update(input: BudgetInput) {
    if (pending.current) return;
    const request = new AbortController();
    pending.current = request;
    const timer = setTimeout(() => request.abort(), 10000);
    setBusy(true); setMessage("");
    try {
      await save(input, request.signal);
      setMessage("预算已保存，当前局与新局立即生效");
    } catch (error) {
      let text = "预算保存未确认，请核对连接与当前上限";
      if (error instanceof Error && error.name !== "AbortError") text = error.message;
      setMessage(text);
    } finally {
      clearTimeout(timer); pending.current = null; setBusy(false);
    }
  }
  return { busy, message, clear: () => setMessage(""), submit, update };
}
export function BudgetSettings({ status, save, disabled = false }: {
  status: ArenaStatus | null; save: SaveBudget; disabled?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [game, setGame] = useState("");
  const [total, setTotal] = useState("");
  const { busy, message, clear, submit, update } = useBudgetSave(save);
  function toggle() {
    if (!open) {
      setGame(status?.game_cap_usd ?? "2"); setTotal(status?.total_cap_usd ?? "20");
      clear();
    }
    setOpen(!open);
  }
  let label = "保存生效";
  if (busy) label = "保存中…";
  let limitLabel = "预算限制：已开启";
  if (status?.budget_limit_enabled === false) limitLabel = "预算限制：已关闭";
  return <div className="arena-budget-settings">
    <button className="arena-budget-toggle" disabled={!status || disabled || busy} role="switch"
      aria-checked={status?.budget_limit_enabled ?? true}
      onClick={() => void update({ budget_limit_enabled: !status?.budget_limit_enabled })}>
      {limitLabel}</button>
    {status?.budget_limit_enabled === false
      && <p className="arena-budget-unlimited">预算限制已关闭（不限额 · 测试畅通）</p>}
    <button disabled={!status || disabled || busy} aria-expanded={open}
      onClick={toggle}>调预算</button>
    {open && <form onSubmit={(event) => void submit(event, game, total)} aria-label="预算设置">
      <p>调整共享费用上限 · USD</p>
      <div className="arena-budget-presets">{PRESETS.map(([each, all]) =>
        <button type="button" key={each} disabled={busy} onClick={() => {
          setGame(each); setTotal(all); clear();
        }}>${each} / ${all}</button>)}</div>
      <label>每局上限 (USD)<input type="number" min="0.10" max="1000" step="any"
        required value={game} disabled={busy} onChange={(event) => setGame(event.target.value)} /></label>
      <label>总上限 (USD)<input type="number" min="0.10" max="10000" step="any"
        required value={total} disabled={busy} onChange={(event) => setTotal(event.target.value)} /></label>
      <button type="submit" disabled={busy || disabled}>{label}</button>
      <small>保留已支出；开启限制时，上限须覆盖已支出与在途预留。重启后继续使用。</small>
    </form>}
    {message && <p role="status">{message}</p>}
  </div>;
}
