/** Finite deterministic musical gestures; no random noise or autonomous loops. */
import type { CueName } from "../types";

export interface Note {
  readonly at: number;
  readonly duration: number;
  readonly frequency: number;
  readonly endFrequency: number;
  readonly type: OscillatorType;
}

const SCORES: Record<CueName, readonly number[]> = {
  deal: [780, 980, 1180, 1380], play: [240, 160], pass: [520, 390],
  tick: [880, 880], bomb: [150, 110, 75], rocket: [330, 660, 990, 1320],
  plane: [440, 554, 659, 880], win: [523, 659, 784, 1047], lose: [440, 349, 262],
};

/** All cues last under 0.8 seconds at 1x, with a quiet click-free envelope. */
export function cueNotes(name: CueName): readonly Note[] {
  let spacing = 0.105;
  let duration = 0.14;
  let type: OscillatorType = "sine";
  if (name === "deal") { spacing = 0.045; duration = 0.035; type = "triangle"; }
  if (name === "play") { spacing = 0.04; duration = 0.065; type = "triangle"; }
  if (name === "tick") { spacing = 0.24; duration = 0.035; }
  return SCORES[name].map((frequency, index) => ({
    at: index * spacing, duration, frequency,
    endFrequency: frequency * 0.8, type,
  }));
}
