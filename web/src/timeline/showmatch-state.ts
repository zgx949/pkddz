/** Display-only dual-segment values; neither union is an old wire payload. */
import type {
  SeatPresentation, ShowmatchBidActionClip, ShowmatchBidOverlay,
  ShowmatchBidOverlayClip, ShowmatchTimeline,
} from "../shared/types";
import type { Immutable, StageState } from "./state";
export interface BidActionState {
  readonly clip: Immutable<ShowmatchBidActionClip>;
  readonly attempt: number;
  readonly key: string;
  readonly elapsedMs: number;
  readonly progress: number;
}
interface Common {
  readonly timeMs: number;
  readonly localTimeMs: number;
  readonly seats: Immutable<readonly SeatPresentation[]>;
  readonly timeline: ShowmatchTimeline;
}
export interface BidStageState extends Common {
  readonly kind: "bid";
  readonly overlay: Immutable<ShowmatchBidOverlay>;
  readonly overlayClip: Immutable<ShowmatchBidOverlayClip>;
  readonly actions: readonly BidActionState[];
  readonly recent: readonly BidActionState[];
  readonly dealProgress: number;
}
export interface PlayStageState extends Common {
  readonly kind: "play";
  readonly state: StageState;
  readonly bid: Immutable<ShowmatchBidOverlay>;
}
export type ShowmatchState = BidStageState | PlayStageState;
