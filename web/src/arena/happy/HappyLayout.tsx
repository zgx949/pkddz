/** Shared spectator shell. Docks move the existing controls without duplicating state. */
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { DramaToggle } from "../../stage/overlay/drama";
import { StageAudioControl } from "../../stage/audio/StageAudioControl";
import type { AudioControl } from "../../stage/audio/useStageAudio";
import background from "../../assets/happy-table-bg.jpg";
import "./happy.css";
import { SEATS, SpectatorProvider, useSpectator } from "../../stage/overlay/spectator";

const DockContext = createContext<HTMLElement | null>(null);
const SettingsContext = createContext<() => void>(() => {});
export function HappySetupButton() {
  const open = useContext(SettingsContext);
  return <button onClick={open}>选好选手，开一局 ›</button>;
}
export function HappyDock({ children }: { children: ReactNode }) {
  const target = useContext(DockContext);
  return target ? createPortal(children, target) : <>{children}</>;
}
export function HappyLayout(props: Parameters<typeof Layout>[0]) {
  return <SpectatorProvider><Layout {...props} /></SpectatorProvider>;
}
function Layout({ mode, game, connected, audio, children, settings,
  limited, lineup, seatNames, multiplier = 1, score = "0", scores, attention = false, active = false }: {
  mode: "happy" | "classic"; game: string | null; connected: boolean;
  audio: AudioControl; children: ReactNode; settings: ReactNode;
  limited: boolean; lineup: string; multiplier?: number; score?: string; scores?: readonly number[];
  seatNames?: readonly string[];
  attention?: boolean; active?: boolean;
}) {
  const { perspectiveSeat, choose, godMode, toggleGod } = useSpectator();
  const names = seatNames ?? lineup.split(" / ");
  const [open, setOpen] = useState(false);
  const [dock, setDock] = useState<HTMLDivElement | null>(null);
  const close = useRef<HTMLButtonElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  useEffect(() => { if (attention) setOpen(true); }, [attention]);
  useEffect(() => { if (open) close.current?.focus(); }, [open]);
  function dismiss() { setOpen(false); trigger.current?.focus(); }
  return <SettingsContext.Provider value={() => setOpen(true)}><main className="happy-shell arena-shell" data-active={active} style={{ backgroundImage: `url(${background})` }}>
    <header className="happy-hud">
      <nav aria-label="模式切换"><a href="/" aria-current={mode === "classic" ? "page" : undefined}>‹ 经典场</a>
        <a href="/?mode=happy-call-rob" aria-current={mode === "happy" ? "page" : undefined}>叫抢场</a>
        <span className="happy-connection" data-ready={connected} title={connected ? "服务已连接" : "服务连接中"}>
          <i />{connected ? "已连接" : "连接中"}</span></nav>
      <div className="happy-tools">
        <div className="happy-sound"><StageAudioControl audio={audio} /></div>
        <DramaToggle />
        <button type="button" onClick={toggleGod} aria-pressed={godMode}
          title="关闭后只显示当前视角的手牌与内心 OS">{godMode ? "上帝视角：开" : "隐藏对手牌"}</button>
        <a href={game ? `/director?game_id=${encodeURIComponent(game)}` : "/director"}>
          {mode === "classic" ? "专业导演台 ↗" : "导演台 ↗"}</a>
        <button ref={trigger} aria-expanded={open} aria-controls="happy-settings" onClick={() => setOpen(!open)}>☷ 选手与设置</button>
      </div>
    </header>
    <div className="happy-stage">{children}</div>
    <DockContext.Provider value={dock}>
      <div className="happy-drawer-shade" hidden={!open} onClick={dismiss} />
      <aside className="happy-drawer" id="happy-settings" hidden={!open} aria-label="选手与设置"
        onKeyDown={(event) => { if (event.key === "Escape") dismiss(); }}>
        <header><div><small>下一局由你来组桌</small><h2>选手与设置</h2></div>
          <button ref={close} onClick={dismiss} aria-label="关闭选手与设置">✕</button></header>
        <p className="happy-model-note">DeepSeek 默认模型：deepseek-flash · 每席独立选择</p>
        {settings}
        <nav className="happy-extra-links" aria-label="专业视图">
          {game && <a href={`/?${mode === "happy" ? "mode=happy-call-rob&" : ""}arena=stage&game=${encodeURIComponent(game)}`} target="_blank" rel="noopener noreferrer">本局大屏 ↗</a>}
          <a href="/stage" target="_blank" rel="noopener noreferrer">专业舞台 ↗</a>
        </nav>
      </aside>
    </DockContext.Provider>
    <footer className="happy-statusbar">
      <div className="happy-totals"><span>本局 <b>{scores?.[perspectiveSeat] ?? score}</b></span>
        <button className="happy-lineup" onClick={() => setOpen(true)} title={lineup}>{lineup || "三席自由选人"}</button>
        <button onClick={() => setOpen(true)}>{limited ? "调预算" : "预算不限"}</button></div>
      <div className="happy-perspectives" role="group" aria-label="观战视角">
        <span>视角</span>{SEATS.map((seat) => <button type="button" key={seat}
          aria-pressed={perspectiveSeat === seat} onClick={() => choose(seat)}
          title={`切换至 ${names[seat] ?? `席位 ${seat}`} 视角`}>
          {String.fromCharCode(65 + seat)}{perspectiveSeat === seat && ` · ${names[seat] ?? `席位 ${seat}`}`}</button>)}
      </div>
      <div className="happy-action-dock" ref={setDock} />
      <div className="happy-status-right"><span className="happy-times">倍 <b>×{multiplier}</b></span>
        <button className="happy-chat" onClick={() => setOpen(true)} aria-label="选人快捷入口">☻ 选人</button></div>
    </footer>
  </main></SettingsContext.Provider>;
}
