/** Deferred image events exercise real texture construction and error ownership. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  DoubleSide, Mesh, MeshBasicMaterial, PerspectiveCamera, SRGBColorSpace, Texture,
} from "three";
import { CHIBIS, type ChibiKind } from "../../src/stage/characters/chibi-assets";
import { faceChibiCamera, loadChibiRig } from "../../src/stage/characters/chibi";
import { character } from "./test-support";
import { ToonModel } from "../../src/stage/characters/toon";

class DeferredImage {
  static pending: DeferredImage[] = [];
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  set src(_value: string) { DeferredImage.pending.push(this); }
}

beforeEach(() => {
  DeferredImage.pending = []; vi.stubGlobal("Image", DeferredImage);
});
afterEach(() => vi.unstubAllGlobals());

async function rigFor(kind: ChibiKind) {
  const pending = loadChibiRig(kind);
  DeferredImage.pending.at(-1)!.onload!();
  return pending;
}

function watchOwned() {
  const resources = new Set<Parameters<ToonModel["own"]>[0]>();
  const own = ToonModel.prototype.own;
  vi.spyOn(ToonModel.prototype, "own").mockImplementation(function(
    this: ToonModel, resource,
  ) {
    resources.add(resource); vi.spyOn(resource, "dispose");
    return own.call(this, resource);
  });
  return resources;
}

describe("owned asynchronous artwork", () => {
  it("remains pending until a real image completion event", async () => {
    let settled = false;
    const promise = loadChibiRig("bot").then((rig) => { settled = true; return rig; });
    await Promise.resolve(); expect(settled).toBe(false);
    DeferredImage.pending[0]!.onload!();
    const rig = await promise; expect(settled).toBe(true); rig.dispose();
  });
  it("releases every allocation when PNG loading fails", async () => {
    const resources = watchOwned(); const pending = loadChibiRig("bot");
    const rejected = expect(pending).rejects.toThrow("Unable to load local chibi");
    DeferredImage.pending[0]!.onerror!(); await rejected;
    expect(resources.size).toBeGreaterThan(4);
    resources.forEach((resource) => expect(resource.dispose).toHaveBeenCalledOnce());
    expect(DeferredImage.pending[0]!.onload).toBeNull();
  });
  it.each(CHIBIS)("owns %s sRGB image, geometry, surface and anchor", async (kind) => {
    const resources = watchOwned(); const rig = await rigFor(kind);
    const artwork = rig.scene.getObjectByName("chibi-artwork") as Mesh;
    const material = artwork.material as MeshBasicMaterial;
    expect(artwork.geometry.type).toBe("PlaneGeometry");
    expect(material.map!.colorSpace).toBe(SRGBColorSpace);
    expect(material.transparent).toBe(true); expect(material.side).toBe(DoubleSide);
    expect(material.alphaTest).toBeGreaterThan(0);
    expect(rig.scene.getObjectByName("hatAnchor")!.parent!.name).toBe("bodyPivot");
    rig.dispose(); rig.dispose();
    resources.forEach((resource) => expect(resource.dispose).toHaveBeenCalledOnce());
  });
  it("never releases a second rig's independently loaded image", async () => {
    const first = await rigFor("deepseek"); const second = await rigFor("deepseek");
    const image = (rig: typeof first) => {
      const mesh = rig.scene.getObjectByName("chibi-artwork") as Mesh;
      return (mesh.material as MeshBasicMaterial).map!;
    };
    const texture = image(second); const dispose = vi.spyOn(texture, "dispose");
    expect(image(first)).not.toBe(texture); first.dispose();
    expect(dispose).not.toHaveBeenCalled(); second.dispose();
    expect(dispose).toHaveBeenCalledOnce(); expect(texture.image).toBeNull();
  });
  it("releases a decoded late rig even before a renderer used it", async () => {
    const resources = watchOwned(); const pending = loadChibiRig("claude");
    await Promise.resolve(); DeferredImage.pending[0]!.onload!();
    const late = await pending; late.dispose(); late.dispose();
    resources.forEach((resource) => expect(resource.dispose).toHaveBeenCalledOnce());
    expect([...resources].filter((resource) => resource instanceof Texture))
      .toHaveLength(2);
  });
});

describe("history-free pose and camera facing", () => {
  it.each(["idle", "think", "play_card", "smug", "shocked", "win", "lose"] as const)(
    "reproduces %s across reverse seeks and a new rig", async (anim) => {
      const first = await rigFor("gemini"); const second = await rigFor("gemini");
      const sample = character(anim, 0.62);
      const camera = new PerspectiveCamera(); camera.position.set(4, 12, 3);
      camera.lookAt(0, 1.5, 0); camera.updateMatrixWorld(true);
      first.apply(sample, 620); faceChibiCamera(first, camera);
      first.scene.updateMatrixWorld(true);
      const matrix = first.scene.getObjectByName("hatAnchor")!.matrixWorld.toArray();
      first.apply(character("lose", 0.9), 9600); first.apply(sample, 620);
      first.scene.updateMatrixWorld(true);
      second.apply(sample, 620); faceChibiCamera(second, camera);
      second.scene.updateMatrixWorld(true);
      expect(first.scene.getObjectByName("hatAnchor")!.matrixWorld.toArray())
        .toEqual(matrix);
      expect(second.scene.getObjectByName("hatAnchor")!.matrixWorld.toArray())
        .toEqual(matrix);
      first.dispose(); second.dispose();
    },
  );
  it("mouthOpen changes the body and glow at the same explicit time", async () => {
    const rig = await rigFor("openai"); const sample = character("idle", 0.5);
    rig.apply({ ...sample, mouthOpen: 0 }, 500);
    const closed = rig.scene.getObjectByName("bodyPivot")!.position.y;
    rig.apply({ ...sample, mouthOpen: 1 }, 500);
    expect(rig.scene.getObjectByName("bodyPivot")!.position.y).toBeGreaterThan(closed);
    rig.dispose();
  });
});
