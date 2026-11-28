/** Q017 local snapshot invariants; this does not replay moves or compute scores. */
import type { OverlayPayload, Timeline } from "../../shared/types";

function validScores(payload: OverlayPayload): boolean {
  const [landlord, first, second] = payload.scores;
  if (payload.status !== "FINISHED" && payload.status !== "FORFEITED") {
    return landlord === 0 && first === 0 && second === 0;
  }
  // Q017 formal results have only these two tuples, independent of animations.
  return (landlord === 2 && first === -1 && second === -1)
    || (landlord === -2 && first === 1 && second === 1);
}

function validSnapshot(payload: OverlayPayload): boolean {
  if (payload.landlord_seat !== 0 || !validScores(payload)) return false;
  if ((payload.turn_id === null) !== (payload.seat === null)) return false;
  if (!["PLAYING", "SUSPENDED"].includes(payload.status)
    && payload.turn_id !== null) return false;
  if (payload.status === "SUSPENDED" && payload.turn_id === null) return false;
  const counts = Object.values(payload.cards_left);
  if (Object.entries(payload.hands).some(([seat, hand]) =>
    hand.length !== payload.cards_left[seat as "0" | "1" | "2"])) return false;
  if (payload.status === "CREATED") {
    return counts.every((count) => count === 0) && payload.last_move === null;
  }
  if (payload.status === "DEALT") {
    return payload.cards_left["0"] === 20 && payload.cards_left["1"] === 17
      && payload.cards_left["2"] === 17 && payload.last_move === null;
  }
  if (payload.status === "FINISHED") {
    const last = payload.last_move;
    return last !== null && payload.cards_left[last.seat] === 0;
  }
  // PLAYING may already have an empty winning hand before GameFinished arrives.
  return true;
}

export function validPresentation(value: Timeline): boolean {
  if (new Set(value.seats.map((seat) => seat.seat)).size !== 3) return false;
  return value.clips.every((clip) => clip.track !== "overlay"
    || validSnapshot(clip.payload));
}
