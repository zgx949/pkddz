import { useEffect, useState } from "react";
import type { AgentLog, AgentLogReader, LogFilters } from "./agent-logs";

export function useAgentLogs(game: string, reader: AgentLogReader | undefined, filters: LogFilters) {
  const [items, setItems] = useState<AgentLog[]>([]);
  const [status, setStatus] = useState("等待连接");
  const [error, setError] = useState("");
  const [trimmed, setTrimmed] = useState(false);
  useEffect(() => {
    const abort = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    let cursor = 0;
    let received = 0;
    setItems([]);
    setError("");
    setTrimmed(false);
    if (!game || !reader) { setStatus("等待连接"); return () => abort.abort(); }
    const poll = async () => {
      setStatus("正在刷新");
      try {
        const page = await reader(game, filters, cursor, abort.signal);
        if (abort.signal.aborted) return;
        cursor = page.next_after_id;
        if (page.items.length) setItems((previous) => {
          const merged = new Map(previous.map((item) => [item.id, item]));
          page.items.forEach((item) => merged.set(item.id, item));
          const ordered = [...merged.values()].sort((a, b) => Date.parse(a.ts) - Date.parse(b.ts) || a.id - b.id);
          return ordered.slice(-500);
        });
        received += page.items.length;
        if (received > 500) setTrimmed(true);
        setError("");
        setStatus("每 2 秒自动刷新");
        timer = setTimeout(poll, page.has_more ? 0 : 2000);
      } catch {
        if (abort.signal.aborted) return;
        setError("对话记录暂不可用，请检查裁判连接；正在自动重试。");
        setStatus("刷新失败");
        timer = setTimeout(poll, 2000);
      }
    };
    void poll();
    return () => { abort.abort(); clearTimeout(timer); };
  }, [game, reader, filters.seat, filters.phase, filters.onlyErrors]);
  return { items, status, error, trimmed };
}
