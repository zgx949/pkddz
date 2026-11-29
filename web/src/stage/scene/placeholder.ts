/** Original procedural seated characters: no external model, texture, or font. */
import {
  AnimationClip, AnimationMixer, BoxGeometry, Group, Mesh,
  MeshStandardMaterial, NumberKeyframeTrack, SphereGeometry,
} from "three";
import { VRMUtils } from "@pixiv/three-vrm";
import type { SeatIndex } from "../../shared/types";
import type { CharacterState } from "../../timeline/state";
import { sampleMotion, type MotionClips } from "./animation";

export interface CharacterRig {
  readonly scene: Group;
  apply(state: CharacterState, timeMs: number): void;
  dispose(): void;
}
export const SEAT_POSITIONS = [
  [0, 1.51, 0.6], [-3, 1.51, -0.8], [3, 1.51, -0.8],
] as const;
const COLORS = ["#c6a268", "#62afba", "#a78aca"] as const;

function box(name: string, size: number[], color: string, position: number[]): Mesh {
  const mesh = new Mesh(new BoxGeometry(size[0], size[1], size[2]),
    new MeshStandardMaterial({ color, roughness: 0.5, metalness: 0.15 }));
  mesh.name = name;
  mesh.position.set(position[0]!, position[1]!, position[2]!);
  return mesh;
}

function head(): Group {
  const group = new Group(); group.name = "head"; group.position.y = 2.3;
  const face = new Mesh(new SphereGeometry(0.34, 24, 20),
    new MeshStandardMaterial({ color: "#f2d9be", roughness: 0.8 }));
  group.add(face);
  group.add(box("hair", [0.69, 0.23, 0.54], "#26353d", [0, 0.22, -0.07]));
  group.add(box("eyeLeft", [0.065, 0.08, 0.045], "#183544", [-0.13, 0.02, 0.31]));
  group.add(box("eyeRight", [0.065, 0.08, 0.045], "#183544", [0.13, 0.02, 0.31]));
  group.add(box("mouth", [0.11, 0.035, 0.04], "#6e3941", [0, -0.14, 0.32]));
  return group;
}

function body(seat: SeatIndex): Group {
  const group = new Group();
  const torso = new Group(); torso.name = "torso"; torso.position.y = 1.55;
  torso.add(box("jacket", [0.76, 0.9, 0.45], COLORS[seat], [0, 0, 0]));
  group.add(torso, head());
  group.add(box("leftArm", [0.18, 0.72, 0.2], COLORS[seat], [-0.51, 1.55, 0.12]));
  group.add(box("rightArm", [0.18, 0.72, 0.2], COLORS[seat], [0.51, 1.55, 0.12]));
  group.add(box("lap", [0.78, 0.23, 0.85], "#263540", [0, 1.03, 0.22]));
  group.add(box("leftLeg", [0.27, 0.95, 0.27], "#263540", [-0.24, 0.5, 0.54]));
  group.add(box("rightLeg", [0.27, 0.95, 0.27], "#263540", [0.24, 0.5, 0.54]));
  return group;
}

function motion(name: string, values: [number, number, number, number]): AnimationClip {
  const tracks = ["head.rotation[x]", "torso.rotation[z]",
    "leftArm.rotation[x]", "rightArm.rotation[z]"];
  return new AnimationClip(name, 1, tracks.map((track, index) =>
    new NumberKeyframeTrack(track, [0, 0.5, 1], [0, values[index]!, values[index]!])));
}

function placeholderMotions(): MotionClips {
  return {
    idle: motion("idle", [0.025, 0.015, -0.25, -0.12]),
    think: motion("think", [0.24, -0.08, -1.7, -0.4]),
    play_card: motion("play_card", [-0.09, 0.18, -0.3, -1.4]),
    smug: motion("smug", [-0.2, -0.16, -0.8, -0.45]),
    shocked: motion("shocked", [-0.28, 0.1, -2.0, -1.1]),
    win: motion("win", [-0.16, 0, -2.8, -2.7]),
    lose: motion("lose", [0.65, 0.28, -0.1, 0.12]),
  };
}

/** Each rig owns its clips, mixer and GPU resources; dispose is idempotent. */
export function createPlaceholder(seat: SeatIndex): CharacterRig {
  const scene = body(seat);
  const mixer = new AnimationMixer(scene);
  const clips = placeholderMotions();
  const mouth = scene.getObjectByName("mouth")!;
  let disposed = false;
  return {
    scene,
    apply(state, timeMs) {
      sampleMotion(mixer, clips, state, timeMs);
      mouth.scale.y = 1 + state.mouthOpen * 7;
      scene.updateMatrixWorld(true);
    },
    dispose() {
      if (disposed) return;
      disposed = true; mixer.stopAllAction(); mixer.uncacheRoot(scene);
      VRMUtils.deepDispose(scene);
    },
  };
}
