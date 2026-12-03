/** Transient cards, PASS and pattern flourishes follow evaluated clips only. */
import type { CSSProperties } from "react";
import type { SeatIndex } from "../../shared/types";
import type { StageState } from "../../timeline/state";
import { Cards } from "./Cards";
import type { HudFacts } from "../overlay/hud-facts";
import { useSpectator, visualSeat } from "../frame/spectator";
export const PATTERNS: Record<string, string> = {
  single: "单张", pair: "对子", triple: "三张", triple_with_single: "三带一",
  triple_with_pair: "三带二", straight: "顺子", pair_straight: "连对", plane: "飞机",
  plane_with_singles: "飞机带单", plane_with_pairs: "飞机带对",
  four_with_two_singles: "四带二单", four_with_two_pairs: "四带二对",
  bomb: "炸弹", rocket: "王炸", spring: "春天",
};
type Name = (seat: SeatIndex) => string;
function moveStyle(state: StageState, perspective: SeatIndex, happy: boolean): CSSProperties {
  const last = state.overlay.last_move;
  if (!last) return {};
  const character = state.characters[last.seat];
  if (!character.active || character.anim !== "play_card") return {};
  const progress = Math.min(1, character.progress * 2.5);
  const starts = happy ? [[0, 170], [160, -480], [-160, -480]] as const
    : [[0, 170], [-450, -160], [450, -160]] as const;
  const [x, y] = starts[visualSeat(last.seat, perspective)];
  return { transform: `translate(${x * (1 - progress)}px, `
    + `${y * (1 - progress)}px) scale(${0.7 + progress * 0.3})` };
}
function PatternEffect({ state }: { state: StageState }) {
  const effect = state.effects.find(({ clip }) =>
    ["bomb", "rocket", "plane", "spring"].includes(clip.payload.fx));
  let kind = effect?.clip.payload.fx;
  let progress = effect?.progress ?? 0;
  const last = state.overlay.last_move;
  if (!kind && last) {
    const character = state.characters[last.seat];
    if (character.active && character.anim === "play_card"
      && ["straight", "pair_straight"].includes(last.move.kind)) {
      kind = undefined;
      return <div className="hud-pattern hud-run" aria-label={PATTERNS[last.move.kind]}
        style={{ transform: `translateX(${(1 - character.progress) * 80}px)` }}>
        <span>◆ ◆ ◆</span><strong>{PATTERNS[last.move.kind]}</strong>
      </div>;
    }
  }
  if (!kind) return null;
  progress = Math.min(1, Math.max(0, progress));
  return <div className={`hud-pattern hud-effect-${kind}`} data-progress={progress}
    style={{ transform: `scale(${0.85 + Math.sin(progress * Math.PI) * 0.15})`,
      opacity: Math.min(1, (1 - progress) * 5) }} aria-label={`${PATTERNS[kind]}特效`}>
    <span aria-hidden="true">{effectSymbol(kind)}</span>
    <strong>{PATTERNS[kind]}</strong>
    <small>精彩一手</small>
  </div>;
}
function effectSymbol(kind: string): string {
  if (kind === "plane") return "✈";
  if (kind === "spring") return "✿";
  if (kind === "rocket") return "↑";
  return "✹";
}
export function MoveDisplay({ state, hud, name, happy = false }: {
  state: StageState; hud?: HudFacts | null; name: Name; happy?: boolean;
}) {
  const { perspectiveSeat } = useSpectator();
  const last = state.overlay.last_move;
  return <>
    <section className="hud-last-move" data-seat={last?.seat}
      data-position={last ? visualSeat(last.seat, perspectiveSeat) : undefined} aria-label="本手待压制牌">
      <p className="hud-last-caption">本手待压制牌</p>
      {!last && <p className="hud-free-lead">无待压制牌</p>}
      {last && <div style={moveStyle(state, perspectiveSeat, happy)}>
        <p className="hud-move-source">
          <span className="hud-move-name" title={name(last.seat)}>
            {name(last.seat)}</span>
          <span className="hud-move-pattern">· {PATTERNS[last.move.kind]}</span>
        </p>
        <Cards text={last.move.text} ids={hud?.lastMoveCardIds} />
      </div>}
    </section>
    {state.subtitles.filter(({ clip }) =>
      /^(要不起|不出|不要|PASS|过)$/i.test(clip.payload.text.trim()),
    ).map(({ clip, progress }) =>
      <div className={`hud-pass hud-pass-${visualSeat(clip.payload.seat, perspectiveSeat)}`}
      data-seat={clip.payload.seat}
      key={clip.id}
      style={{ transform: `rotate(-8deg) scale(${1 + progress * 0.08})` }}
      aria-label={`${name(clip.payload.seat)} PASS`}><b>不要</b><span>PASS</span></div>)}
    <PatternEffect state={state} />
  </>;
}
