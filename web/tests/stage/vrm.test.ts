/** Official plugin parsing and explicit catalog security/resource boundaries. */
import { describe, expect, it, vi } from "vitest";
import { FileLoader } from "three";
import { VRM } from "@pixiv/three-vrm";
import { createVrmLoader, loadVrm, trustedVrmUrl } from "../../src/stage/characters/vrm";
import { loadRigs } from "../../src/stage/characters/rigs";
import {
  character,
  sceneTimeline,
  syntheticVrm,
  syntheticVrmDocument,
} from "./test-support";

const origin = "http://localhost:5173";
describe("trusted standard VRM boundary", () => {
  it.each([
    "https://example.com/model.vrm",
    "data:model.vrm",
    "/other/model.vrm",
    "/media/model.vrm?token=secret",
    "http://user:secret@localhost:5173/media/a.vrm",
    "/media/a.vrm#fragment",
    "/media/../outside.vrm",
  ])("rejects %s before IO", (url) => {
    expect(() => trustedVrmUrl(url, origin)).toThrow(DOMException);
  });
  it("does not interpret unconfigured timeline character IDs as URLs", async () => {
    const load = vi.spyOn(FileLoader.prototype, "load");
    const seats = sceneTimeline().seats.map((seat) => ({
      ...seat,
      character: "https://invalid/model.vrm",
    }));
    const rigs = await loadRigs(seats, {}, origin);
    expect(rigs).toHaveLength(3);
    expect(load).not.toHaveBeenCalled();
    rigs.forEach((rig) => rig.dispose());
  });
  it("rejects external dependencies before IO", async () => {
    const load = vi.spyOn(FileLoader.prototype, "load");
    const loader = createVrmLoader();
    await expect(
      loader.parseAsync(
        JSON.stringify({
          asset: { version: "2.0" },
          buffers: [{ uri: "https://example.com/secret.bin", byteLength: 4 }],
          scenes: [{ nodes: [] }],
          scene: 0,
        }),
        "",
      ),
    ).rejects.toMatchObject({ name: "SecurityError" });
    expect(load).not.toHaveBeenCalled();
  });
  it("parses synthetic VRMC_vrm with the official plugin", async () => {
    const loader = createVrmLoader();
    const gltf = await loader.parseAsync(syntheticVrmDocument(), "");
    expect(gltf.userData.vrm).toBeInstanceOf(VRM);
    const { motions } = syntheticVrm();
    vi.spyOn(loader, "loadAsync").mockResolvedValue(gltf);
    const rig = await loadVrm({ url: "/media/synthetic.vrm", motions }, origin, loader);
    rig.apply(character("win", 0.5), 500);
    const vrm: VRM = gltf.userData.vrm;
    expect(vrm.humanoid.getNormalizedBoneNode("head")!.rotation.x).toBeCloseTo(0.3);
    rig.dispose();
  });
  it("accepts synthetic VRM and rejects non-VRM results", async () => {
    const loader = createVrmLoader();
    const gltf = await loader.parseAsync(
      JSON.stringify({ asset: { version: "2.0" }, scenes: [{ nodes: [] }], scene: 0 }),
      "",
    );
    const { vrm, motions } = syntheticVrm();
    const load = vi.spyOn(loader, "loadAsync").mockResolvedValue(gltf);
    await expect(
      loadVrm({ url: "/media/synthetic.vrm", motions }, origin, loader),
    ).rejects.toThrow("GLTF did not contain a VRM");
    gltf.userData.vrm = vrm;
    const rig = await loadVrm({ url: "/media/synthetic.vrm", motions }, origin, loader);
    expect(load).toHaveBeenLastCalledWith(`${origin}/media/synthetic.vrm`);
    expect(rig.scene).toBe(vrm.scene);
    rig.dispose();
  });
  it("releases completed rigs on partial load failure", async () => {
    const loader = vi.spyOn(FileLoader.prototype, "load");
    const { motions } = syntheticVrm();
    await expect(
      loadRigs(
        sceneTimeline().seats,
        {
          [sceneTimeline().seats[0].character]: {
            url: "https://invalid/model.vrm",
            motions,
          },
        },
        origin,
      ),
    ).rejects.toMatchObject({ name: "SecurityError" });
    expect(loader).not.toHaveBeenCalled();
  });
});
