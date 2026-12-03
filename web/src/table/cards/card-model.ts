/** Concrete ID mapping mirrors core/cards.py: rank * 4 + ♠♥♣♦, then X/D. */
export const RANKS = [..."DX2AKQJT9876543"];
const ascending = "3456789TJQKA2XD";
const suits = ["♠", "♥", "♣", "♦"] as const;
export const RANK_NAMES: Record<string, string> = {
  "3": "三", "4": "四", "5": "五", "6": "六", "7": "七", "8": "八",
  "9": "九", T: "十", J: "J", Q: "Q", K: "K", A: "A", "2": "二",
  X: "小王", D: "大王",
};
export interface CardFace { rank: string; suit: string; id?: number }
export function rankForId(id: number): string {
  if (id === 52) return "X";
  if (id === 53) return "D";
  return ascending[Math.floor(id / 4)] ?? "";
}
export function validCardIds(ids: readonly number[]): boolean {
  return new Set(ids).size === ids.length && ids.every((id) =>
    Number.isInteger(id) && id >= 0 && id < 54);
}
export function sortedRanks(text: string): string {
  return [...text].sort((a, b) => RANKS.indexOf(a) - RANKS.indexOf(b)).join("");
}
export function matchesHand(ids: readonly number[], text: string): boolean {
  return validCardIds(ids) && sortedRanks(ids.map(rankForId).join(""))
    === sortedRanks(text);
}
function concreteFace(id: number): CardFace {
  let suit = "";
  if (id < 52) suit = suits[id % 4] ?? "";
  return { rank: rankForId(id), suit, id };
}
export function cardFaces(text: string, ids?: readonly number[] | null): CardFace[] {
  if (ids && matchesHand(ids, text)) {
    return [...ids].sort((a, b) =>
      RANKS.indexOf(rankForId(a)) - RANKS.indexOf(rankForId(b)) || a % 4 - b % 4,
    ).map(concreteFace);
  }
  return [...sortedRanks(text)].map((rank) => ({ rank, suit: "" }));
}
/** Exact evidence wins; rank-only snapshots consume a deterministic multiset. */
export function selectedCards(faces: readonly CardFace[], text: string,
  ids?: readonly number[] | null): number[] {
  if (!text || text === "PASS") return [];
  if (ids && matchesHand(ids, text) && faces.every((face) => face.id !== undefined)) {
    const selected = new Set(ids);
    return faces.flatMap((face, index) => selected.has(face.id!) ? [index] : []);
  }
  const remaining = [...text];
  return faces.flatMap((face, index) => {
    const at = remaining.indexOf(face.rank);
    if (at < 0) return [];
    remaining.splice(at, 1);
    return [index];
  });
}
export function readHand(text: string): string {
  return [...text].map((rank) => RANK_NAMES[rank] ?? rank).join("、");
}
export function rankCounts(hands: Readonly<Record<"0" | "1" | "2", string>>) {
  const text = Object.values(hands).join("");
  return RANKS.map((rank) => ({
    rank, count: [...text].filter((r) => r === rank).length,
  }));
}
export function faceLabel(rank: string): string {
  if (rank === "T") return "10";
  if (rank === "D" || rank === "X") return RANK_NAMES[rank] ?? rank;
  return rank;
}
