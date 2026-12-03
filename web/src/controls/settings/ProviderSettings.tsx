import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { inspectionApi, validBaseUrl, type InspectionApi, type Provider } from "../../audit/inspection/inspection-api";
import { ROSTER } from "./roster";
import type { SeatKind } from "../../arena/session/types";
import "../../audit/inspection/inspection.css";

const ProviderContext = createContext<{ providers: Provider[]; update: (items: Provider[]) => void;
  error: string; reload: () => void; api: InspectionApi }>({ providers: [], update: () => {}, error: "", reload: () => {}, api: inspectionApi });
export function ProviderCatalog({ children, api = inspectionApi }: { children: ReactNode; api?: InspectionApi }) {
  const [items, update] = useState<Provider[]>([]);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const abort = new AbortController();
    void api.providers(abort.signal).then((data) => {
      if (!abort.signal.aborted) { update(data); setError(""); }
    }).catch((e: Error) => { if (!abort.signal.aborted) setError(e.message); });
    return () => abort.abort();
  }, [api, revision]);
  return <ProviderContext.Provider value={{ providers: items, update, error, api,
    reload: () => setRevision((n) => n + 1) }}>{children}</ProviderContext.Provider>;
}
export function useModelLabel() {
  const { providers } = useContext(ProviderContext);
  return (kind: SeatKind) => {
    const provider = providers.find((p) => p.kind === kind);
    return `${ROSTER[kind]}${provider ? ` · ${provider.model_id}` : ["deepseek", "openai", "claude", "gemini"].includes(kind) ? " · 模型待服务确认" : ""}`;
  };
}
export function ProviderSettings({ saved }: { saved?: () => void }) {
  const { providers, update, error: loadError, reload, api } = useContext(ProviderContext);
  const [drafts, setDrafts] = useState<Provider[]>([]);
  const [keys, setKeys] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const pending = useRef<AbortController | null>(null);
  useEffect(() => { setDrafts(providers); }, [providers]);
  useEffect(() => () => { pending.current?.abort(); }, []);
  function change(kind: string, field: "model_id" | "base_url", value: string) {
    setDrafts((previous) => previous.map((p) => p.kind === kind ? { ...p, [field]: value } : p));
    setNotice("");
  }
  function edited(p: Provider) {
    const original = providers.find((item) => item.kind === p.kind);
    return !!keys[p.kind]?.trim() || p.model_id.trim() !== original?.model_id.trim()
      || p.base_url.trim() !== original?.base_url.trim();
  }
  async function save() {
    if (busy) return;
    setNotice(""); setError("");
    const changes = drafts.filter(edited);
    if (!changes.length) { setNotice("配置未改变"); return; }
    if (changes.some((p) => !p.model_id.trim() || !validBaseUrl(p.base_url.trim()))) {
      setError("请输入模型名称；API 地址须为 https:// 或 http://127.0.0.1、http://localhost，不能含账号密码、查询参数或片段。"); return;
    }
    const abort = new AbortController(); pending.current = abort; setBusy(true);
    try {
      const result = await api.saveProviders(changes.map((p) => ({ kind: p.kind,
        model_id: p.model_id.trim(), base_url: p.base_url.trim(),
        ...(keys[p.kind]?.trim() ? { api_key: keys[p.kind]!.trim() } : {}) })), abort.signal);
      if (abort.signal.aborted) return;
      setKeys({}); update(result); setNotice("已保存，将于下一局生效"); saved?.();
    } catch (e) { if (!abort.signal.aborted) setError(e instanceof Error ? e.message : "保存失败，请重试"); }
    finally { if (!abort.signal.aborted) setBusy(false); }
  }
  return <details className="provider-settings"><summary>模型与 API 接口配置 <small>四家供应商 · 下一局生效</small></summary>
    <p>当前配置模型如下；正在进行的对局以日志中的实际 model_id 为准。Key 仅用于提交替换，永不显示现有 Key。</p>
    {loadError && <div role="status">{loadError}<button onClick={reload}>重试加载配置</button></div>}
    <div className="provider-grid">{drafts.map((p) => <fieldset key={p.kind} disabled={busy}>
      <legend>{ROSTER[p.kind]}</legend>
      <div className="provider-badges"><span>{p.protocol}</span><span data-configured={p.configured}>{p.configured ? "已配置 Key" : "未配置 Key"}</span><span>{p.pricing_mode === "priced" ? "已定价" : "费用未知"}</span></div>
      <label>模型名称<input aria-label={`${p.label}模型名称`} value={p.model_id} autoComplete="off"
        onChange={(e) => change(p.kind, "model_id", e.target.value)} /></label>
      <div className="provider-suggestions">{p.suggested_models.map((model) => <button key={model} type="button"
        onClick={() => change(p.kind, "model_id", model)}>{model}</button>)}</div>
      <label>API 接口地址（Base URL）<input aria-label={`${p.label} Base URL`} value={p.base_url} type="url"
        onChange={(e) => change(p.kind, "base_url", e.target.value)} aria-invalid={edited(p) && !validBaseUrl(p.base_url.trim())} /></label>
      <label>替换 API Key（可选）<input aria-label={`${p.label}替换 API Key`} type="password" autoComplete="new-password"
        placeholder="留空则沿用当前已配置 Key" value={keys[p.kind] ?? ""}
        onChange={(e) => setKeys((previous) => ({ ...previous, [p.kind]: e.target.value }))} /></label>
    </fieldset>)}</div>
    {error && <p className="inspection-error" role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {!!drafts.length && <button disabled={busy} onClick={() => void save()}>{busy ? "正在保存…" : "保存模型与接口配置"}</button>}
  </details>;
}
