/** Immutable facts and mutable presentation state remain separate. */
import type {
  CameraPreset,
  Event,
  OverrideFile,
  Timeline,
} from "../../shared/types";
import type { StageState } from "../../timeline/evaluate";
import type { GameSummary, TrackSummary } from "../session/adapter";

export interface PublicationBarrier {
  id: number;
  game: string;
  selection: number;
  document: OverrideFile;
  confirmedRev: number | null;
  phase: "sending" | "uncertain" | "acknowledged";
}

export interface DirectorSnapshot {
  connection: "disconnected" | "connecting" | "connected" | "failed";
  busy: boolean;
  saving: boolean;
  error: string;
  notice: string;
  tracks: TrackSummary[];
  games: GameSummary[];
  track: string;
  game: string;
  timeline: Timeline | null;
  events: readonly Event[];
  preview: StageState | null;
  time: number;
  playing: boolean;
  rate: number;
  camera: CameraPreset | null;
  draft: OverrideFile | null;
  savedFile: OverrideFile | null;
  dirty: boolean;
  editable: boolean;
  documentKnown: boolean;
  publication: { document: OverrideFile; confirmedRev: number | null } | null;
  publicationBarrier: PublicationBarrier | null;
  recoveryFile: OverrideFile | null;
  retainedCandidate: OverrideFile | null;
}
export const initial = (): DirectorSnapshot => ({
  connection: "disconnected",
  busy: false,
  saving: false,
  error: "",
  notice: "",
  tracks: [],
  games: [],
  track: "",
  game: "",
  timeline: null,
  events: [],
  preview: null,
  time: 0,
  playing: false,
  rate: 1,
  camera: null,
  draft: null,
  savedFile: null,
  dirty: false,
  editable: false,
  documentKnown: false,
  publication: null,
  publicationBarrier: null,
  recoveryFile: null,
  retainedCandidate: null,
});
export function freeze<Value>(value: Value): Value {
  if (value && typeof value === "object") {
    Object.values(value).forEach(freeze);
    Object.freeze(value);
  }
  return value;
}
