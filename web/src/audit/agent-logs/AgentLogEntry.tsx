import { memo, useState } from "react";
import type { AgentLog } from "./agent-logs";

export function jsonText(value: unknown): string {
  if (typeof value === "string") return value;
  return JSON.stringify(value, null, 2) ?? "";
}
function Bubble({ value }: { value: unknown }) {
  if (!value || typeof value !== "object") return <pre>{jsonText(value)}</pre>;
  const message = value as Record<string, unknown>;
  return <div className={`agent-bubble role-${String(message.role)}`}>
    <b>{String(message.role ?? "message")}</b>
    <pre>{jsonText(message.content)}</pre>
    <Reasoning value={message} />
    {Array.isArray(message.tool_calls) && <pre>{jsonText(message.tool_calls)}</pre>}
    {message.name != null && <small>{String(message.name)}</small>}
  </div>;
}
/** Providers put native thought fields at different depths in their raw response. */
export function reasoningTexts(value: unknown, depth = 0): string[] {
  if (depth > 8 || !value || typeof value !== "object") return [];
  if (Array.isArray(value)) return value.flatMap((v) => reasoningTexts(v, depth + 1));
  return Object.entries(value).flatMap(([key, child]) => {
    if (["reasoning_content", "thinking", "reason"].includes(key) && child != null)
      return [jsonText(child)];
    return reasoningTexts(child, depth + 1);
  });
}
function Reasoning({ value }: { value: unknown }) {
  const thoughts = [...new Set(reasoningTexts(value))];
  return thoughts.length ? <section className="agent-reasoning" aria-label="模型原生推理"><h3>模型原生推理 / 思考</h3>
    {thoughts.map((text, n) => <pre key={n}>{text}</pre>)}</section> : null;
}
function Conversation({ item }: { item: AgentLog }) {
  return <div className="agent-conversation">
    <section aria-label="输入"><h3>输入 / Messages</h3>
      {item.request.system != null && <Bubble value={{ role: "system", content: item.request.system }} />}
      {item.request.prompt != null && <Bubble value={{ role: "user", content: item.request.prompt }} />}
      {item.request.messages.map((message, index) => <Bubble key={index} value={message} />)}
      {!!item.request.tools.length && <p>可用工具：{item.request.tools.map(String).join(" · ")}</p>}
      {!item.request.messages.length && item.request.system == null && item.request.prompt == null
        && <p className="muted">此事件未记录消息正文，详情见原始 JSON。</p>}
    </section>
    <section aria-label="输出"><h3>输出 / Tool Calls / Text</h3>
      <Reasoning value={item.response} />
      {item.response.text != null && <Bubble value={{ role: "assistant", content: item.response.text }} />}
      {item.response.tool_calls.map((call, index) => <div className="agent-tool" key={index}>
        <b>{String(call.name ?? "tool")}</b><pre>{JSON.stringify(call).length < 120 ? jsonText(call).replace(/\n\s*/g, " ") : jsonText(call)}</pre>
      </div>)}
      {item.kind === "BidRequestStarted" && <p>请求已开始，等待完整审计记录。</p>}
    </section>
  </div>;
}
function Entry({ item, seatLabel }: { item: AgentLog; seatLabel?: string }) {
  const [raw, setRaw] = useState(false);
  const [copied, setCopied] = useState("");
  const [expanded, setExpanded] = useState(false);
  const copy = async () => {
    try { await navigator.clipboard.writeText(JSON.stringify(item, null, 2)); setCopied("已复制"); }
    catch { setCopied("复制失败，请从原始 JSON 手动复制"); }
  };
  const kind = item.kind === "call" ? "LLM 调用" : item.kind === "BidToolCalled" ? "工具执行" : "请求开始";
  return <details className={`agent-entry${item.error ? " agent-entry-error" : ""}`}
    onToggle={(event) => setExpanded(event.currentTarget.open)}>
    <summary><strong>{item.phase === "bid" ? "叫抢" : "出牌"} · {seatLabel ?? `${item.seat}号位`} · {item.agent_id}</strong>
      <span>{kind} · 决策 / 回合 {item.turn_id} · {item.model_id ?? "模型未记录"}</span>
      <time>{item.ts}</time>
      <span>{item.latency_ms ?? "—"} ms · 输入 {item.input_tokens ?? "—"} / 输出 {item.output_tokens ?? "—"} tokens · {costText(item.cost_usd)}</span>
      {item.error && <b className="agent-error-label">调用出错：{item.error.summary}</b>}
    </summary>
    {expanded && <div className="agent-entry-body"><div className="agent-entry-actions">
      <button onClick={() => setRaw(!raw)}>{raw ? "对话视图" : "原始 JSON"}</button>
      <button onClick={() => void copy()}>复制 JSON</button><span role="status">{copied}</span>
    </div>
      {raw ? <pre aria-label="调用原始 JSON">{JSON.stringify(item, null, 2)}</pre> : <Conversation item={item} />}
      {item.error && <section className="agent-error" aria-label="错误详情">
        <h3>错误详情</h3><pre>{jsonText(item.error.details)}</pre>
      </section>}
    </div>}
  </details>;
}
export const AgentLogEntry = memo(Entry);

function costText(value: number | null) {
  if (value === null) return "费用未知";
  return `$${value}`;
}
