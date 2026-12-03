/** Optional, display-only facts; never added to the frozen show protocol. */
import type { SeatIndex } from "../../shared/types";

export interface HudFacts {
  bottomText?: string | null;
  bottomCards?: readonly number[] | null;
  cardIdsBySeat?: Readonly<Record<"0" | "1" | "2", readonly number[]>> | null;
  lastMoveCardIds?: readonly number[] | null;
  turnTimer?: {
    seat: SeatIndex;
    remainingMs: number;
    maxMs: number;
    frozen: boolean;
  } | null;
  modeLabel?: string;
}
