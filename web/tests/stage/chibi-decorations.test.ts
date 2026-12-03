/** Explicit anchors replace species offsets and remain tied to the actual seat. */
import { describe, expect, it, vi } from "vitest";
import { Group } from "three";
import { evaluate } from "../../src/timeline/evaluate";
import { createDecorations } from "../../src/stage/environment/decorations";
import { createPlaceholder, type CharacterRig } from "../../src/stage/characters/placeholder";
import { createSceneAssets } from "../../src/stage/render/scene-assets";
import { sceneTimeline } from "./test-support";
import { ToonModel } from "../../src/stage/characters/toon";

function anchored(): CharacterRig {
  const rig = createPlaceholder(0);
  const pivot = new Group(); pivot.name = "bodyPivot";
  const anchor = new Group(); anchor.name = "hatAnchor"; anchor.position.y = 2.56;
  pivot.add(anchor); rig.scene.add(pivot); return rig;
}

describe("anchor and decoration ownership", () => {
  it("prefers hatAnchor over head, with no identity-dependent offsets", () => {
    const rig = anchored(); rig.scene.userData.chibi = "deepseek";
    const decorations = createDecorations([rig]);
    const hat = decorations.hats[0]!;
    expect(hat.parent!.name).toBe("hatAnchor");
    expect(hat.position.toArray()).toEqual([0, 0, 0]);
    const before = hat.matrixWorld.toArray();
    rig.scene.getObjectByName("bodyPivot")!.rotation.z = 0.2;
    rig.scene.updateMatrixWorld(true);
    expect(hat.matrixWorld.toArray()).not.toEqual(before);
    decorations.dispose(); decorations.dispose();
    expect(rig.scene.getObjectByName("landlord-hat")).toBeUndefined(); rig.dispose();
  });
  it("falls back to head, then scene for configured VRM and unknown rigs", () => {
    const first = createPlaceholder(0);
    const second = { scene: new Group(), apply() {}, dispose() {} };
    const decorations = createDecorations([first, second]);
    expect(decorations.hats[0]!.parent!.name).toBe("head");
    expect(decorations.hats[1]!.parent).toBe(second.scene);
    expect(decorations.hats[1]!.position.y).toBe(2.9);
    decorations.dispose(); first.dispose(); second.dispose();
  });
  it("reordered [2,0,1] seats switch one landlord hat and return exactly", () => {
    const rigs = [anchored(), anchored(), anchored()];
    const decorations = createDecorations(rigs);
    const state = evaluate(sceneTimeline(), 0);
    const indices = [2, 0, 1];
    [0, 1, 2, 0].forEach((landlord) => {
      decorations.apply({ ...state, overlay: { ...state.overlay,
        landlord_seat: landlord as 0 | 1 | 2 } }, indices);
      expect(decorations.hats.map((hat) => hat.visible))
        .toEqual(indices.map((seat) => seat === landlord));
    });
    decorations.dispose(); rigs.forEach((rig) => {
      expect(rig.scene.getObjectByName("landlord-hat")).toBeUndefined(); rig.dispose();
    });
  });
  it.each(["champagne-rail", "orange-hat-crown"])(
    "releases partial assets after %s throws synchronously", (name) => {
      const rigs = [anchored(), anchored(), anchored()];
      const resources: ReturnType<typeof vi.spyOn>[] = [];
      const own = ToonModel.prototype.own; const shape = ToonModel.prototype.shape;
      vi.spyOn(ToonModel.prototype, "own").mockImplementation(function(
        this: ToonModel, resource,
      ) { resources.push(vi.spyOn(resource, "dispose"));
        return own.call(this, resource); });
      vi.spyOn(ToonModel.prototype, "shape").mockImplementation(function(
        this: ToonModel, parent, geometry, part,
      ) {
        if (part.name === name) throw new Error("synchronous asset constructor");
        return shape.call(this, parent, geometry, part);
      });
      expect(() => createSceneAssets(rigs)).toThrow("synchronous asset constructor");
      expect(resources.length).toBeGreaterThan(4);
      resources.forEach((dispose) => expect(dispose).toHaveBeenCalledOnce());
      rigs.forEach((rig) => {
        expect(rig.scene.getObjectByName("landlord-hat")).toBeUndefined();
        rig.dispose();
      });
    },
  );
});
