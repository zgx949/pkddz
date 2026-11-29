/** Explicit trusted VRM boundary; timeline.character is an ID, never a fetch URL. */
import { AnimationMixer } from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { VRM, VRMLoaderPlugin, VRMUtils } from "@pixiv/three-vrm";
import type { CharacterRig } from "./placeholder";
import { sampleMotion, validateMotions, type MotionClips } from "./animation";

export interface VrmAsset {
  readonly url: string;
  /** Clips must target the loaded VRM normalized humanoid bone names. */
  readonly motions: MotionClips;
}
export type VrmCatalog = Readonly<Record<string, VrmAsset>>;
export class SceneModelError extends Error {}

/** Only explicitly configured same-origin /media/ .vrm files are permitted. */
export function trustedVrmUrl(value: string, origin: string): string {
  const url = new URL(value, origin);
  if (url.origin !== origin || url.username || url.password || url.search || url.hash
    || !url.pathname.startsWith("/media/") || !url.pathname.endsWith(".vrm")) {
    throw new DOMException(
      "VRM must be an approved same-origin /media/ asset", "SecurityError",
    );
  }
  return url.href;
}

function rejectExternalResources(json: unknown): void {
  if (!json || typeof json !== "object") return;
  const source = json as Record<string, unknown>;
  checkUris(source.buffers); checkUris(source.images);
}

function checkUris(resources: unknown): void {
  if (!Array.isArray(resources)) return;
  resources.forEach((resource: unknown) => {
    if (!resource || typeof resource !== "object" || !("uri" in resource)) return;
    const uri: unknown = resource.uri;
    if (typeof uri === "string" && !uri.startsWith("data:")) {
      throw new DOMException("VRM must embed all buffers and images", "SecurityError");
    }
  });
}

/** Official plugin with embedded assets; injected loaders support offline tests. */
export function createVrmLoader(): GLTFLoader {
  const loader = new GLTFLoader();
  loader.register((parser) => ({ name: "pkddz-embedded-resources",
    beforeRoot: async () => { rejectExternalResources(parser.json); },
  }));
  loader.register((parser) => new VRMLoaderPlugin(parser));
  return loader;
}

/** No spring physics/look-at delta: normalize pose, sample clips, then apply aa. */
export function createVrmRig(vrm: VRM, motions: MotionClips): CharacterRig {
  validateMotions(motions);
  VRMUtils.rotateVRM0(vrm);
  const mixer = new AnimationMixer(vrm.scene);
  let disposed = false;
  return {
    scene: vrm.scene,
    apply(state, timeMs) {
      vrm.humanoid.resetNormalizedPose();
      sampleMotion(mixer, motions, state, timeMs);
      vrm.humanoid.update();
      vrm.expressionManager?.resetValues();
      vrm.expressionManager?.setValue("aa", state.mouthOpen);
      vrm.expressionManager?.update();
      vrm.scene.updateMatrixWorld(true);
    },
    dispose() {
      if (disposed) return;
      disposed = true; mixer.stopAllAction(); mixer.uncacheRoot(vrm.scene);
      VRMUtils.deepDispose(vrm.scene);
    },
  };
}

/** Loading/model errors recover to 2D; security policy errors retain their identity. */
export async function loadVrm(
  asset: VrmAsset, origin: string, loader = createVrmLoader(),
): Promise<CharacterRig> {
  const url = trustedVrmUrl(asset.url, origin);
  validateMotions(asset.motions);
  const gltf = await loader.loadAsync(url);
  const vrm: unknown = gltf.userData.vrm;
  if (!(vrm instanceof VRM)) {
    VRMUtils.deepDispose(gltf.scene);
    throw new SceneModelError("GLTF did not contain a VRM humanoid");
  }
  return createVrmRig(vrm, asset.motions);
}
