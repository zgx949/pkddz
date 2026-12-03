/** A paper-card fan; its only motion comes from supplied show progress. */
import type { CSSProperties } from "react";
import { cardFaces, faceLabel, readHand, selectedCards, type CardFace } from "./card-model";
import type { LiftSelection } from "../frame/spectator";
import { handFan } from "./hand-fan";

function Card({ face, index, spread, selected }: {
  face: CardFace; index: number; spread: number; selected: boolean;
}) {
  const style = {
    "--card-index": index,
    transform: `translate(${(1 - spread) * (180 - index * 26)}px, `
      + `${(1 - spread) * -55}px) rotate(${(1 - spread) * (index - 8) * 3}deg)`,
  } as CSSProperties;
  return <span className="stage-card hud-card"
    data-rank={face.rank} data-suit={face.suit}
    data-card-id={face.id} data-selected={selected || undefined} style={style} aria-hidden="true">
    <b>{["D", "X"].includes(face.rank) ? "JOKER" : faceLabel(face.rank)}</b><i>{face.suit}</i>
    <span className="hud-card-watermark">{face.suit}</span>
    {!face.suit && !["D", "X"].includes(face.rank) && <span className="happy-rank-watermark">{faceLabel(face.rank)}</span>}
  </span>;
}
export function Cards({ text, ids, empty = "空手", spread = 1, hidden = false, selection }: {
  text: string; ids?: readonly number[] | null; empty?: string; spread?: number;
  hidden?: boolean; selection?: LiftSelection | null;
}) {
  if (!text) return <p className="hud-hand-empty">{empty}</p>;
  if (hidden) return <div className="hud-cards happy-hidden-hand" role="img"
    aria-label={`暗牌：${text.length} 张`}>
    {Array.from({ length: text.length }, (_, index) => <span
      className="happy-card-back" aria-hidden="true" key={index}>♠</span>)}
  </div>;
  const faces = cardFaces(text, ids);
  const selected = new Set(selection ? selectedCards(faces, selection.text, selection.ids) : []);
  return <div className="hud-cards" style={{ "--hand-count": text.length, "--hand-step": `${handFan(text.length).step}px` } as CSSProperties} role="img" aria-label={`手牌：${readHand(text)}`}>
    {faces.map((face, index) =>
      <Card key={face.id ?? `${index}-${face.rank}`} face={face} index={index}
        spread={spread} selected={selected.has(index)} />)}
  </div>;
}
export function CardBacks() {
  return <div className="hud-backs" role="img" aria-label="三张底牌等待揭示">
    {[0, 1, 2].map((index) => <span key={index}>♠</span>)}
  </div>;
}
