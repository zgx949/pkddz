/** A paper-card fan; its only motion comes from supplied show progress. */
import type { CSSProperties } from "react";
import { cardFaces, faceLabel, readHand, type CardFace } from "./card-model";

function Card({ face, index, spread }: {
  face: CardFace; index: number; spread: number;
}) {
  const style = {
    "--card-index": index,
    transform: `translate(${(1 - spread) * (180 - index * 26)}px, `
      + `${(1 - spread) * -55}px) rotate(${(1 - spread) * (index - 8) * 3}deg)`,
  } as CSSProperties;
  return <span className="stage-card hud-card"
    data-rank={face.rank} data-suit={face.suit}
    data-card-id={face.id} style={style} aria-hidden="true">
    <b>{["D", "X"].includes(face.rank) ? "JOKER" : faceLabel(face.rank)}</b><i>{face.suit}</i>
    <span className="hud-card-watermark">{face.suit}</span>
    {!face.suit && !["D", "X"].includes(face.rank) && <span className="happy-rank-watermark">{faceLabel(face.rank)}</span>}
  </span>;
}
export function Cards({ text, ids, empty = "空手", spread = 1 }: {
  text: string; ids?: readonly number[] | null; empty?: string; spread?: number;
}) {
  if (!text) return <p className="hud-hand-empty">{empty}</p>;
  return <div className="hud-cards" style={{ "--hand-count": text.length } as CSSProperties} role="img" aria-label={`手牌：${readHand(text)}`}>
    {cardFaces(text, ids).map((face, index) =>
      <Card key={`${index}-${face.rank}`} face={face} index={index} spread={spread} />)}
  </div>;
}
export function CardBacks() {
  return <div className="hud-backs" role="img" aria-label="三张底牌等待揭示">
    {[0, 1, 2].map((index) => <span key={index}>♠</span>)}
  </div>;
}
