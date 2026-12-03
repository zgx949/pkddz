/** Derive only newly crossed presentation cues; initial/seek frames stay quiet. */
import type { FxName } from "../../shared/types";
import type { ActiveClip, StageState } from "../../timeline/state";
import type { AudioFrame, AudioOptions, CueName } from "../types";

export interface Cue {
  readonly id: string;
  readonly sequence: number;
  readonly name: CueName;
}

const EFFECTS: Record<Exclude<FxName, "spring">, CueName> = {
  bomb: "bomb", rocket: "rocket", plane: "plane",
  alert_one: "tick", alert_two: "tick",
};
const PASSES = new Set(["要不起", "不出", "过", "PASS"]);

function crossed(item: ActiveClip, previous: number, current: number): boolean {
  return item.clip.start_ms > previous && item.clip.start_ms <= current;
}

function springResult(state: StageState): CueName | null {
  const anim = state.characters[0].anim;
  if (anim === "win" || anim === "lose") return anim;
  if (!["FINISHED", "FORFEITED"].includes(state.overlay.status)) return null;
  const results: Record<number, CueName> = { [-1]: "lose", 1: "win" };
  return results[Math.sign(state.overlay.scores[0])] ?? null;
}

function effectCues(frame: AudioFrame, previous: number): Cue[] {
  if (!frame.state) return [];
  const cues: Cue[] = [];
  for (const item of frame.state.effects) {
    if (!crossed(item, previous, frame.state.timeMs)) continue;
    const { clip } = item;
    const fx = clip.payload.fx;
    let name: CueName | null = null;
    if (fx === "spring") name = springResult(frame.state);
    else name = EFFECTS[fx];
    if (name) cues.push({ id: clip.id, sequence: clip.event_seq, name });
  }
  return cues;
}

function actionCues(frame: AudioFrame, previous: number): Cue[] {
  if (!frame.state) return [];
  const cues: Cue[] = [];
  for (const character of frame.state.characters) {
    const clip = character.clip;
    if (!clip || !character.active || clip.start_ms <= previous) continue;
    let name: CueName | null = null;
    if (character.anim === "play_card") name = "play";
    if (character.seat === 0 && character.anim === "win") name = "win";
    if (character.seat === 0 && character.anim === "lose") name = "lose";
    if (name) cues.push({ id: clip.id, sequence: clip.event_seq, name });
  }
  return cues;
}

function passCues(frame: AudioFrame, previous: number): Cue[] {
  if (!frame.state) return [];
  return frame.state.subtitles.filter((item) =>
    PASSES.has(item.clip.payload.text)
    && crossed(item, previous, frame.state!.timeMs)).map(({ clip }) => ({
    id: clip.id, sequence: clip.event_seq, name: "pass",
  }));
}

function reservedCues(
  frame: AudioFrame, previous: number, resolve: AudioOptions["resolveSoundEffect"],
): Cue[] {
  if (!frame.state || !resolve) return [];
  const cues: Cue[] = [];
  for (const item of frame.state.soundEffects) {
    if (!crossed(item, previous, frame.state.timeMs)) continue;
    const name = resolve(item.clip);
    if (name) cues.push({ id: item.clip.id, sequence: item.clip.event_seq, name });
  }
  return cues;
}

/** Prefer explicit sfx/fx to a generic action for the same event; cap polyphony. */
export function collectCues(
  previous: AudioFrame, frame: AudioFrame, options: AudioOptions,
): readonly Cue[] {
  if (!previous.state || !frame.state) return [];
  const time = previous.state.timeMs;
  const cues = [
    ...reservedCues(frame, time, options.resolveSoundEffect),
    ...effectCues(frame, time), ...passCues(frame, time), ...actionCues(frame, time),
  ];
  if (previous.state.overlay.status !== "DEALT"
    && frame.state.overlay.status === "DEALT") {
    cues.push({ id: frame.state.overlayClipId, sequence: -1, name: "deal" });
  }
  const sequences = new Set<number>();
  return cues.filter((cue) => {
    if (sequences.has(cue.sequence)) return false;
    sequences.add(cue.sequence); return true;
  }).slice(0, 2);
}
