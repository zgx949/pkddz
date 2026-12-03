import { useEffect, useRef, useState } from "react";
import type { AgentLogReader } from "./agent-logs";
import { AgentLogEntry } from "./AgentLogEntry";
import { useAgentLogs } from "./use-agent-logs";
import "./agent-logs.css";

export function AgentLogPanel({ game, reader }: { game: string; reader?: AgentLogReader }) {
  const [seat, setSeat] = useState("");
  const [phase, setPhase] = useState("");
  const [onlyErrors, setOnlyErrors] = useState(false);
  const [follow, setFollow] = useState(true);
  const logs = useAgentLogs(game, reader, { seat, phase, onlyErrors });
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (follow && list.current) list.current.scrollTop = list.current.scrollHeight;
  }, [logs.items, follow]);
  return <section className="panel agent-log-panel" aria-labelledby="agent-log-heading">
    <div className="panel-heading"><h2 id="agent-log-heading">Agent 对话监控（输入 / 输出）</h2>
      <span role="status">{game || "尚未选择对局"} · {logs.status}</span></div>
    <div className="agent-log-filters">
      <label>监控席位<select value={seat} onChange={(event) => setSeat(event.target.value)}>
        <option value="">全部席位</option>{[0, 1, 2].map((number) => <option key={number} value={number}>{number}号位</option>)}
      </select></label>
      <label>监控阶段<select value={phase} onChange={(event) => setPhase(event.target.value)}>
        <option value="">全部阶段</option><option value="bid">叫抢</option><option value="play">出牌</option>
      </select></label>
      <label><input type="checkbox" checked={onlyErrors} onChange={(event) => setOnlyErrors(event.target.checked)} />仅看报错</label>
      <label><input type="checkbox" checked={follow} onChange={(event) => setFollow(event.target.checked)} />自动滚动</label>
    </div>
    {logs.error && <p className="error-banner" role="alert">{logs.error}</p>}
    {!game && <p className="empty-note">选择一局，即可查看 Agent 的输入、输出和工具调用。</p>}
    {game && !reader && <p className="empty-note">请连接裁判服务以读取本局对话记录，凭证仅保存在本页内存。</p>}
    {game && reader && !logs.error && !logs.items.length && <p className="empty-note">
      尚无符合筛选条件的模型调用。纯本地 Bot 对局可能没有 LLM 记录。</p>}
    <div ref={list} className="agent-log-list" aria-label="Agent 对话列表">
      {logs.items.map((item) => <AgentLogEntry key={item.id} item={item} />)}
    </div>
    {logs.trimmed && <p className="muted">面板保留最近 500 条记录；完整历史可按接口游标查询。</p>}
  </section>;
}
