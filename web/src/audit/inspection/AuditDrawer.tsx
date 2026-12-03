import { useEffect, useRef, useState } from "react";
import { AgentLogEntry } from "../agent-logs/AgentLogEntry";
import type { AgentLog } from "../agent-logs/agent-logs";
import { inspectionApi, InspectionError, type AuditGame, type InspectionApi } from "./inspection-api";
import "./inspection.css";
const SEATS = ["下方席", "左方席", "右方席"];
export function AuditDrawer({ game, running, close, api = inspectionApi }: {
  game: string | null; running: boolean; close: () => void; api?: InspectionApi;
}) {
  const [games, setGames] = useState<AuditGame[]>([]);
  const [selected, select] = useState(game ?? "");
  const [items, setItems] = useState<AgentLog[]>([]);
  const [listError, setListError] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [realtime, setRealtime] = useState(running);
  const [revision, refresh] = useState(0);
  const [seat, setSeat] = useState("");
  const [phase, setPhase] = useState("");
  const [onlyErrors, setOnlyErrors] = useState(false);
  const [trimmed, setTrimmed] = useState(false);
  const closeButton = useRef<HTMLButtonElement>(null);
  const selectedRef = useRef(selected); selectedRef.current = selected;
  useEffect(() => { closeButton.current?.focus(); }, []);
  useEffect(() => { if (game) select(game); }, [game]);
  useEffect(() => {
    const abort = new AbortController();
    setListError("");
    void api.games(abort.signal).then((recent) => {
      if (abort.signal.aborted) return;
      setGames(recent);
      if (!selectedRef.current && recent[0]) select(recent[0].game_id);
    }).catch((e) => { if (!abort.signal.aborted) setListError(message(e)); });
    return () => abort.abort();
  }, [api, revision]);
  useEffect(() => {
    const abort = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let cursor = 0;
    let count = 0;
    setItems([]); setError(""); setTrimmed(false); setLoading(false);
    if (!selected) return () => abort.abort();
    async function poll() {
      setLoading(true);
      try {
        const page = await api.calls(selected, cursor, abort.signal);
        if (abort.signal.aborted) return;
        cursor = page.next_after_id; count += page.items.length;
        setItems((previous) => [...new Map([...previous, ...page.items].map((item) => [item.id, item])).values()].slice(-2000));
        setTrimmed(count > 2000); setError("");
        if (page.has_more || realtime) timer = setTimeout(poll, page.has_more ? 0 : 2000);
      } catch (e) {
        if (abort.signal.aborted) return;
        setError(message(e));
        if (realtime && !(e instanceof InspectionError && e.status === 404)) timer = setTimeout(poll, 2000);
      } finally { if (!abort.signal.aborted) setLoading(false); }
    }
    void poll();
    return () => { abort.abort(); clearTimeout(timer); };
  }, [api, selected, revision, realtime]);
  const errors = items.filter((item) => item.error);
  const filtered = items.filter((item) => (!seat || String(item.physical_seat ?? item.seat) === seat)
    && (!phase || item.phase === phase) && (!onlyErrors || item.error));
  function jump(item: AgentLog) {
    setSeat(""); setPhase(""); setOnlyErrors(false);
    // Commit cleared filters before opening and scrolling the native details element.
    setTimeout(() => {
      const entry = document.getElementById(`audit-call-${item.id}`);
      const details = entry?.querySelector("details");
      if (details) details.open = true;
      entry?.scrollIntoView?.({ behavior: "smooth", block: "center" });
    }, 0);
  }
  return <aside className="audit-drawer" role="dialog" aria-modal="false" aria-label="日志审计"
    onKeyDown={(e) => { if (e.key === "Escape") close(); }}>
    <header><div><small>同源只读 · 无需裁判 Token</small><h2>日志审计</h2></div>
      <button ref={closeButton} onClick={close} aria-label="关闭日志审计">✕</button></header>
    <div className="audit-toolbar"><label>当前对局<select value={selected} onChange={(e) => select(e.target.value)}>
      {!selected && !games.length && <option value="">暂无近期对局</option>}
      {selected && !games.some((g) => g.game_id === selected) && <option value={selected}>{selected} · 当前局</option>}
      {games.map((g) => <option key={g.game_id} value={g.game_id}>{g.game_id} · {g.status} · {g.call_count} 次 / {g.error_count} 错误</option>)}
    </select></label><button onClick={() => refresh((n) => n + 1)}>刷新日志</button>
      <label><input type="checkbox" checked={realtime} onChange={(e) => setRealtime(e.target.checked)} />实时轮询（2 秒）</label></div>
    {(listError || error) && <p className="inspection-error" role="alert">{listError || error}</p>}
    {!!errors.length && <section className="audit-faults" aria-label="报错置顶摘要"><h3>本局故障 · {errors.length} 条</h3>
      {errors.map((item) => <button key={item.id} onClick={() => jump(item)}>
        <strong>{SEATS[item.physical_seat ?? item.seat]} · {item.model_id ?? "模型未记录"}</strong>
        <span>{item.phase === "bid" ? "叫抢" : "出牌"} · 第 {item.turn_id} 步：{item.error?.summary} ↘</span>
      </button>)}</section>}
    <div className="audit-filters"><label>物理席位<select value={seat} onChange={(e) => setSeat(e.target.value)}>
      <option value="">全部席位</option>{SEATS.map((name, n) => <option key={n} value={n}>{name}</option>)}
    </select></label><label>阶段<select value={phase} onChange={(e) => setPhase(e.target.value)}>
      <option value="">全部阶段</option><option value="bid">叫抢</option><option value="play">出牌</option>
    </select></label><label>状态<select value={onlyErrors ? "errors" : "all"} onChange={(e) => setOnlyErrors(e.target.value === "errors")}>
      <option value="all">全部状态</option><option value="errors">仅看报错</option></select></label></div>
    <p className="audit-meta" role="status">{loading ? "正在加载…" : `${filtered.length} 条调用${realtime ? " · 每 2 秒增量拉取" : " · 实时轮询已关闭"}`}</p>
    {!filtered.length && !error && !listError && !loading && <p>暂无符合条件的模型调用。本地 Bot 可能没有 LLM 日志。</p>}
    <div className="agent-log-list" aria-label="审计对话列表">{filtered.map((item) => <div key={`${selected}:${item.id}`} id={`audit-call-${item.id}`}>
      <AgentLogEntry item={item} seatLabel={SEATS[item.physical_seat ?? item.seat]} /></div>)}</div>
    {trimmed && <p>当前显示最近 2000 条调用，可选择历史局重新查询。</p>}
  </aside>;
}
function message(error: unknown) { return error instanceof InspectionError ? error.message : "日志暂不可用，请刷新重试。"; }
