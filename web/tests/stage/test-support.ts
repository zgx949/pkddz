/** Deterministic synthetic state/VRM assets for T32; never fetches real models. */
import { AnimationClip, Bone, Group, NumberKeyframeTrack } from "three";
import {
  VRM,
  VRMExpression,
  VRMExpressionManager,
  VRMHumanoid,
  VRMRequiredHumanBoneName,
  type VRMHumanBones,
} from "@pixiv/three-vrm";
import type { AnimName, Timeline } from "../../src/shared/types";
import { evaluate } from "../../src/timeline/evaluate";
import raw from "../timeline/fixtures/backend-samples.json";
import { MOTIONS, type MotionClips } from "../../src/stage/characters/animation";

export function sceneTimeline(): Timeline {
  const samples = raw as unknown as Record<string, { timeline: Timeline }>;
  const timeline = structuredClone(samples.base!.timeline);
  timeline.duration_ms = 10000;
  const overlay = timeline.clips.find((clip) => clip.track === "overlay")!;
  timeline.clips = [{ ...overlay, start_ms: 0, duration_ms: 10000 }];
  return timeline;
}

export function seekTimes(duration: number): number[] {
  let seed = 0x32a958;
  return Array.from({ length: 80 }, () => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return Math.floor((seed / 0x100000000) * (duration + 1));
  });
}

export function character(anim: AnimName, progress = 0.5) {
  return {
    ...evaluate(sceneTimeline(), 0).characters[0],
    anim,
    progress,
    elapsedMs: progress * 1000,
    active: true,
  };
}

export function syntheticVrm() {
  const scene = new Group();
  const entries = Object.values(VRMRequiredHumanBoneName).map((name, index) => {
    const node = new Bone();
    node.name = name;
    node.position.set(index * 0.04, 0.2 + index * 0.1, 0);
    scene.add(node);
    return [name, { node }];
  });
  const humanoid = new VRMHumanoid(Object.fromEntries(entries) as VRMHumanBones);
  // Official VRMHumanoidLoaderPlugin attaches this root; reproduce its public contract.
  scene.add(humanoid.normalizedHumanBonesRoot);
  const expressionManager = new VRMExpressionManager();
  expressionManager.registerExpression(new VRMExpression("aa"));
  const vrm = new VRM({
    scene,
    humanoid,
    expressionManager,
    meta: {
      metaVersion: "1",
      name: "T32 synthetic skeleton",
      authors: ["test"],
      licenseUrl: "https://opensource.org/license/mit",
    },
  });
  const head = humanoid.getNormalizedBoneNode("head")!;
  const clips = MOTIONS.map((name, index) => [
    name,
    new AnimationClip(name, 1, [
      new NumberKeyframeTrack(
        `${head.name}.rotation[x]`,
        [0, 1],
        [0, (index + 1) * 0.1],
      ),
    ]),
  ]);
  return { vrm, motions: Object.fromEntries(clips) as MotionClips };
}

/** Minimal embedded GLTF/VRMC_vrm payload exercises the actual official parser. */
export function syntheticVrmDocument(): string {
  const names = Object.values(VRMRequiredHumanBoneName);
  const nodes = names.map((name, index) => ({
    name,
    translation: [index * 0.04, 0.2 + index * 0.1, 0],
  }));
  return JSON.stringify({
    asset: { version: "2.0" },
    scenes: [
      {
        nodes: names.map((_name, index) => index),
      },
    ],
    scene: 0,
    nodes,
    extensionsUsed: ["VRMC_vrm"],
    extensions: {
      VRMC_vrm: {
        specVersion: "1.0",
        meta: {
          name: "Synthetic T32",
          authors: ["test"],
          licenseUrl: "https://vrm.dev/licenses/1.0/",
        },
        humanoid: {
          humanBones: Object.fromEntries(
            names.map((name, index) => [name, { node: index }]),
          ),
        },
      },
    },
  });
}
