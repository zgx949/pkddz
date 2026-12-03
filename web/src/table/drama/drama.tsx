/** Spectator sidecar, deliberately outside the frozen timeline payloads. */
import { createContext, useContext, useState, type ReactNode } from "react";
import type { SeatIndex, ShowmatchDramaCue } from "../../shared/types";
import "./drama.css";
import { useSpectator, visualSeat } from "../frame/spectator";

export type DramaCue = ShowmatchDramaCue;
interface DramaContextValue { cues: readonly DramaCue[]; enabled: boolean;
  toggle: () => void; seatNames: readonly string[] | null }
const DramaContext = createContext<DramaContextValue>({
  cues: [], enabled: true, seatNames: null, toggle: () => {},
});
export function DramaProvider({ live, children }: {
  live: { drama_cues?: readonly DramaCue[]; role_labels?: readonly { display_name: string }[] | null } | null; children: ReactNode;
}) {
  const [enabled, setEnabled] = useState(true);
  return <DramaContext.Provider value={{ cues: live?.drama_cues ?? [], enabled, seatNames: live?.role_labels?.map((role) => role.display_name) ?? null,
    toggle: () => setEnabled((value) => !value) }}>{children}</DramaContext.Provider>;
}
export function DramaToggle() {
  const { enabled, toggle } = useContext(DramaContext);
  let label = "内心弹幕：关";
  if (enabled) label = "内心弹幕：开";
  return <button type="button" className="drama-toggle" aria-pressed={enabled}
    onClick={toggle}>{label}</button>;
}
const names = ["傲娇俏皮", "TVB御姐", "安逸川妹"];
const thinking = ["小俏正在疯狂算牌…", "阿姐正在优雅拆牌…", "川妹儿正在盘算，莫慌…"];
function Bubble({ cue, enabled }: { cue: DramaCue; enabled: boolean }) {
  const { perspectiveSeat } = useSpectator();
  return <div className={`drama-seat drama-seat-${visualSeat(cue.seat, perspectiveSeat)}`} data-seat={cue.seat}
    data-emotion={cue.emotion}>
    {cue.taunt && <div className="drama-speech" aria-label="嘴炮气泡">
      <small>{cue.persona_name}</small><p>{cue.taunt}</p></div>}
    {enabled && cue.reason && <div className="drama-thought" aria-label="内心独白">
      <small>💭 {cue.persona_name} · 观众专属</small><p>「{cue.reason}」</p></div>}
  </div>;
}
export function DramaOverlay({ time, thinkingSeat = null }: {
  time: number; thinkingSeat?: SeatIndex | null;
}) {
  const { cues, enabled, seatNames } = useContext(DramaContext);
  const { perspectiveSeat, godMode } = useSpectator();
  const privateVisible = (seat: SeatIndex) => godMode || seat === perspectiveSeat;
  const active = cues.filter((cue) => cue.start_ms <= time
    && time < cue.start_ms + cue.duration_ms && (cue.taunt || cue.reason));
  const latest = new Map<SeatIndex, DramaCue>();
  for (const cue of active) {
    const previous = latest.get(cue.seat);
    if (!previous || cue.start_ms > previous.start_ms
      || (cue.start_ms === previous.start_ms && cue.seq > previous.seq))
      latest.set(cue.seat, cue);
  }
  const recent = cues.filter((cue) => privateVisible(cue.seat) && cue.reason && cue.start_ms <= time
    && time < cue.start_ms + Math.max(6000, cue.duration_ms)).slice(-2);
  if (!active.some((cue) => cue.taunt || (enabled && cue.reason))
    && (!enabled || (!recent.length && thinkingSeat === null))) return null;
  return <div className="drama-overlay" aria-label="牌桌小剧场">
    {[...latest.values()].map((cue) => <Bubble key={`${cue.seq}:${cue.seat}`} cue={cue}
      enabled={enabled && privateVisible(cue.seat)} />)}
    {enabled && thinkingSeat !== null && privateVisible(thinkingSeat) && <div
      className={`drama-thinking drama-thinking-${visualSeat(thinkingSeat, perspectiveSeat)}`}
      data-seat={thinkingSeat} aria-label="人设思考中">
      <small>💭 {seatNames?.[thinkingSeat] ?? names[thinkingSeat]}</small><p>{seatNames ? `${seatNames[thinkingSeat]}正在思考…` : thinking[thinkingSeat]}</p>
      <span aria-hidden="true">{"·".repeat(1 + Math.floor(time / 450) % 3)}</span>
    </div>}
    {enabled && recent.length > 0 && <div className="drama-danmaku"
      aria-label="内心弹幕">{recent.map((cue) => <p key={`${cue.seq}:${cue.seat}`}
        style={{ transform: `translateX(${60 - Math.min(1,
          (time - cue.start_ms) / 6000) * 120}px)` }}>
        💭 {cue.persona_name}：{cue.reason}</p>)}</div>}
  </div>;
}

/** Optional live sidecars are strictly checked; old servers may omit them. */
export function validDramaCues(value: unknown): boolean {
  if (value === undefined) return true;
  if (!Array.isArray(value)) return false;
  return value.every((cue: unknown) => {
    if (!cue || typeof cue !== "object") return false;
    const row = cue as Record<string, unknown>;
    return [0, 1, 2].includes(Number(row.seat)) && typeof row.seat === "number"
      && [row.seq, row.start_ms, row.duration_ms].every((item) =>
        Number.isSafeInteger(item) && Number(item) >= 0)
      && [row.persona_name, row.move_text, row.taunt, row.reason]
        .every((item) => typeof item === "string")
      && ["neutral", "thinking", "smug", "shocked", "happy", "sad", "angry"]
        .includes(String(row.emotion)) && (row.is_thinking === undefined
          || typeof row.is_thinking === "boolean");
  });
}
