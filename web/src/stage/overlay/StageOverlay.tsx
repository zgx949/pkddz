/** FR-STG-06: present T29 StageState verbatim, with no history or game rules. */
import type { AnimName, OverlayPayload, SeatIndex, SeatPresentation } from "../../shared/types";
import type { Immutable, StageState } from "../../timeline/state";
import "./overlay.css";

const seats = [0, 1, 2] as const;
const ranks: Record<string, string> = {
  "3": "三", "4": "四", "5": "五", "6": "六", "7": "七", "8": "八",
  "9": "九", T: "十", J: "J", Q: "Q", K: "K", A: "A", "2": "二",
  X: "小王", D: "大王",
};
const actions: Record<AnimName, string> = {
  idle: "待机", think: "思考", play_card: "出牌", smug: "得意",
  shocked: "震惊", win: "胜利动作", lose: "失败动作",
};
const statuses: Record<OverlayPayload["status"], string> = {
  CREATED: "等待发牌", DEALT: "已发牌", PLAYING: "对局进行中",
  SUSPENDED: "对局已挂起", FINISHED: "正式终局", FORFEITED: "判负终局",
};
const patterns: Record<string, string> = {
  single: "单张", pair: "对子", triple: "三张", triple_with_single: "三带一",
  triple_with_pair: "三带二", straight: "顺子", pair_straight: "连对", plane: "飞机",
  plane_with_singles: "飞机带单", plane_with_pairs: "飞机带对",
  four_with_two_singles: "四带二单", four_with_two_pairs: "四带二对",
  bomb: "炸弹", rocket: "王炸",
};

export function readHand(text: string): string {
  return [...text].map((rank) => ranks[rank] ?? rank).join("、");
}
export function formatTime(time: number): string {
  const milliseconds = Math.floor(Math.max(0, time));
  const minutes = Math.floor(milliseconds / 60000).toString().padStart(2, "0");
  const seconds = (Math.floor(milliseconds / 1000) % 60).toString().padStart(2, "0");
  return `${minutes}:${seconds}.${(milliseconds % 1000).toString().padStart(3, "0")}`;
}
function Hand({ text, empty }: { text: string; empty: string }) {
  if (text === "") return <p className="stage-hand-empty">{empty}</p>;
  return <div className="stage-hand" role="img" aria-label={`手牌：${readHand(text)}`}>
    {[...text].map((rank, index) => <span className={`stage-card rank-${rank}`}
      key={`${index}-${rank}`} aria-hidden="true">
      {rank === "T" ? "10" : rank === "X" || rank === "D" ? ranks[rank] : rank}
    </span>)}
  </div>;
}
function SeatPanel({ seat, presentation, state }: {
  seat: SeatIndex; presentation: Immutable<SeatPresentation>; state: StageState;
}) {
  const overlay = state.overlay;
  const key = String(seat) as "0" | "1" | "2";
  const score = overlay.scores[seat];
  const active = overlay.seat === seat;
  return <section className={`stage-seat stage-seat-${seat}`} data-active={active}
    aria-label={`座位 ${seat} ${presentation.display_name}`}>
    <header className="stage-seat-heading">
      <span className="stage-seat-number">0{seat + 1}</span>
      <h2>{presentation.display_name || `座位 ${seat}`}</h2>
      <span className={`stage-role ${overlay.landlord_seat === seat ? "is-landlord" : ""}`}>
        {overlay.landlord_seat === seat ? "地主" : "农民"}</span>
      <span className="stage-remaining">剩余 <strong>{overlay.cards_left[key]}</strong> 张</span>
    </header>
    <Hand text={overlay.hands[key]} empty={overlay.status === "CREATED" ? "尚未发牌" : "空手"} />
    <footer className="stage-seat-footer">
      <span className="stage-action" data-action={state.characters[seat].anim}>
        {actions[state.characters[seat].anim]}</span>
      <span>{active ? (overlay.status === "SUSPENDED" ? "行动已挂起" : "当前行动") : ""}</span>
      <span className="stage-score">正式分 <strong>{score > 0 ? `+${score}` : score}</strong></span>
    </footer>
  </section>;
}

export interface StageOverlayProps {
  state: StageState;
  seats: Immutable<readonly SeatPresentation[]>;
  durationMs: number;
  playing: boolean;
}
export function StageOverlay({ state, seats: presentations, durationMs, playing }: StageOverlayProps) {
  const overlay = state.overlay;
  const last = overlay.last_move;
  function name(seat: SeatIndex): string {
    return presentations.find((item) => item.seat === seat)?.display_name || `座位 ${seat}`;
  }
  return <div className="stage-overlay">
    <div className="stage-time" aria-label="演出时间">
      <span>演出时间 · {playing ? "播放" : "暂停"}</span>
      <time>{formatTime(state.timeMs)} <small>/ {formatTime(durationMs)}</small></time>
    </div>
    <div className="stage-round">
      <p className="eyebrow">{statuses[overlay.status]}</p>
      <h1>{overlay.status === "FINISHED" || overlay.status === "FORFEITED"
        ? "本局结束" : overlay.turn_id === null ? "等待行动" : `第 ${overlay.turn_id} 回合`}</h1>
      <p>{overlay.seat === null ? "无活动行动座位" :
        `${name(overlay.seat)} · ${overlay.status === "SUSPENDED" ? "行动挂起" : "当前行动"}`}</p>
    </div>
    <section className="stage-last-move" aria-label="本手待压制牌">
      <p className="eyebrow">本手待压制牌</p>
      {last === null ? <p className="stage-free-lead">无待压制牌</p> : <>
        <p className="stage-last-owner">{name(last.seat)} · {patterns[last.move.kind]}</p>
        <Hand text={last.move.text} empty="无待压制牌" />
      </>}
    </section>
    {seats.map((seat) => {
      const presentation = presentations.find((item) => item.seat === seat);
      if (presentation === undefined) return null;
      return <SeatPanel seat={seat} key={seat} presentation={presentation} state={state} />;
    })}
    <div className="stage-subtitles" aria-label="字幕">
      {state.subtitles.map(({ clip }) => <p key={clip.id}>
        <span>{name(clip.payload.seat)}</span>{clip.payload.text}
      </p>)}
    </div>
  </div>;
}
