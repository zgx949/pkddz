/** FR-STG-03/07: absolute sampling of seven clips, shared by placeholders and VRM. */
import { AnimationClip, AnimationMixer, LoopOnce } from "three";
import type { AnimName } from "../../shared/types";
import type { CharacterState } from "../../timeline/state";

export type MotionClips = Readonly<Record<AnimName, AnimationClip>>;
export const MOTIONS = [
  "idle", "think", "play_card", "smug", "shocked", "win", "lose",
] as const satisfies readonly AnimName[];

/** Seek resets action-local time before setTime, including backwards/held seeks. */
export function sampleMotion(
  mixer: AnimationMixer, clips: MotionClips,
  character: CharacterState, timeMs: number,
): void {
  mixer.stopAllAction();
  const clip = clips[character.anim];
  const action = mixer.clipAction(clip);
  action.reset().setLoop(LoopOnce, 1);
  action.clampWhenFinished = true;
  action.play();
  let seconds = character.progress * clip.duration;
  if (character.anim === "idle") seconds = (timeMs / 1000) % clip.duration;
  mixer.setTime(seconds);
}

/** A catalog must explicitly provide all seven already-retargeted motion clips. */
export function validateMotions(clips: MotionClips): void {
  MOTIONS.forEach((name) => {
    if (!(clips[name] instanceof AnimationClip)
      || !Number.isFinite(clips[name].duration)
      || clips[name].duration <= 0 || clips[name].tracks.length === 0) {
      throw new RangeError(`Missing or empty motion: ${name}`);
    }
  });
}
