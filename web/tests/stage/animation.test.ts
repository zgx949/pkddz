/** Seven real mixer actions, synthetic official VRM, and 20ms mouth samples. */
import { describe, expect, it, vi } from "vitest";
import { AnimationMixer } from "three";
import { evaluate } from "../../src/timeline/evaluate";
import { MOTIONS, sampleMotion } from "../../src/stage/characters/animation";
import { createPlaceholder } from "../../src/stage/characters/placeholder";
import { createVrmRig } from "../../src/stage/characters/vrm";
import { character, sceneTimeline, seekTimes, syntheticVrm } from "./test-support";

describe("absolute seven-motion mixer/VRM sampling", () => {
  it.each(MOTIONS)("samples %s with setTime, including reverse seeks", (name) => {
    const { vrm, motions } = syntheticVrm();
    const mixer = new AnimationMixer(vrm.scene);
    const sample = vi.spyOn(mixer, "setTime");
    sampleMotion(mixer, motions, character(name, 0.25), 250);
    const expected = vrm.humanoid.getNormalizedBoneNode("head")!.rotation.x;
    sampleMotion(mixer, motions, character("win", 1), 9999);
    sampleMotion(mixer, motions, character(name, 0.25), 250);
    expect(sample).toHaveBeenLastCalledWith(0.25);
    expect(vrm.humanoid.getNormalizedBoneNode("head")!.rotation.x).toBe(expected);
    expect(expected).toBeCloseTo((MOTIONS.indexOf(name) + 1) * 0.025);
  });
  it.each(MOTIONS)("applies %s to normalized VRM and the procedural rig", (name) => {
    const { vrm, motions } = syntheticVrm();
    const rig = createVrmRig(vrm, motions);
    const placeholder = createPlaceholder(0);
    const mouth = { ...character(name), mouthOpen: 0.65 };
    rig.apply(mouth, 500);
    placeholder.apply(mouth, 500);
    expect(vrm.expressionManager!.getValue("aa")).toBe(0.65);
    expect(vrm.humanoid.getRawBoneNode("head")!.quaternion.toArray()).not.toEqual([
      0, 0, 0, 1,
    ]);
    expect(placeholder.scene.getObjectByName("mouth")!.scale.y).toBe(5.55);
    rig.dispose();
    placeholder.dispose();
  });
  it("preserves poses over 80 seeks and resets silence", () => {
    const { vrm, motions } = syntheticVrm();
    const rig = createVrmRig(vrm, motions);
    const times = seekTimes(9999);
    const pose = (time: number) => {
      const name = MOTIONS[Math.floor(time / 1000) % MOTIONS.length]!;
      rig.apply(
        { ...character(name, (time % 1000) / 1000), mouthOpen: (time % 5) / 4 },
        time,
      );
      return vrm.scene.toJSON();
    };
    const expected = times.map(pose);
    [...times].reverse().forEach(pose);
    times.forEach((time, index) => expect(pose(time)).toEqual(expected[index]));
    rig.apply(character("idle"), 0);
    expect(vrm.expressionManager!.getValue("aa")).toBe(0);
    rig.dispose();
  });
  it("uses the existing 20ms evaluated envelope, including exact boundaries", () => {
    const timeline = sceneTimeline();
    timeline.clips.push({
      id: "mouth",
      event_seq: 1,
      track: "audio:0",
      start_ms: 0,
      duration_ms: 100,
      payload: { src: "/media/audio/synthetic.wav", envelope: "synthetic" },
    });
    const { vrm, motions } = syntheticVrm();
    const rig = createVrmRig(vrm, motions);
    const samples = { synthetic: [0.1, 0.8, 0.3, 1, 0] };
    [0, 19, 20, 39, 40, 59, 60, 79, 80, 99, 100, 20].forEach((time) => {
      const state = evaluate(timeline, time, samples);
      rig.apply(state.characters[0], state.timeMs);
      expect(vrm.expressionManager!.getValue("aa")).toBe(
        samples.synthetic[Math.floor(time / 20)] ?? 0,
      );
    });
    rig.dispose();
  });
  it("releases owned geometry/materials only once", () => {
    const rig = createPlaceholder(2);
    const geometry = rig.scene.getObjectByName("jacket")!;
    const disposed = vi.fn();
    geometry.traverse((object) => {
      if ("geometry" in object) {
        const mesh = object as import("three").Mesh;
        mesh.geometry.addEventListener("dispose", disposed);
      }
    });
    rig.dispose();
    rig.dispose();
    expect(disposed).toHaveBeenCalledTimes(1);
  });
});
