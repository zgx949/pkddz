/** Owned transparent artwork on camera-facing WebGL acrylic standees. */
import {
  CylinderGeometry, DoubleSide, Group, Mesh, MeshBasicMaterial,
  MeshStandardMaterial, PlaneGeometry, SRGBColorSpace, Texture,
  type PerspectiveCamera,
} from "three";
import { CHIBI_ASSETS, type ChibiKind } from "./chibi-assets";
import { applyChibiMotion } from "./chibi-motion";
import type { CharacterRig } from "./placeholder";
import { ToonModel } from "./toon";

export const CHIBI_SIZE = 2.65;

/** An image belongs to one texture and one rig, including pending/error paths. */
export function loadPng(texture: Texture, url: string): Promise<void> {
  return new Promise((resolve, reject) => {
    const image = new Image();
    const clear = () => { image.onload = null; image.onerror = null; };
    image.onload = () => {
      clear(); texture.image = image; texture.needsUpdate = true; resolve();
    };
    image.onerror = () => {
      clear(); reject(new Error(`Unable to load local chibi artwork: ${url}`));
    };
    image.src = url;
  });
}

function artwork(model: ToonModel, texture: Texture, kind: ChibiKind): Group {
  const facing = model.pivot(model.root, "chibi-facing", [0, 0.05, 0]);
  const body = model.pivot(facing, "bodyPivot", [0, 0, 0]);
  const geometry = model.own(new PlaneGeometry(CHIBI_SIZE, CHIBI_SIZE));
  const surface = model.own(new MeshBasicMaterial({
    map: texture, transparent: true, alphaTest: 0.025, side: DoubleSide,
    depthWrite: true, toneMapped: false,
  }));
  const picture = new Mesh(geometry, surface); picture.name = "chibi-artwork";
  picture.position.y = CHIBI_SIZE / 2; body.add(picture);
  const edge = model.own(new MeshBasicMaterial({
    map: texture, color: CHIBI_ASSETS[kind].tint, transparent: true,
    alphaTest: 0.025, opacity: 0.18, side: DoubleSide, depthWrite: false,
    toneMapped: false,
  }));
  const acrylic = new Mesh(geometry, edge); acrylic.name = "acrylic-edge";
  acrylic.position.set(0, CHIBI_SIZE / 2, -0.018);
  acrylic.scale.setScalar(1.018); body.add(acrylic);
  model.pivot(body, "hatAnchor", [0, CHIBI_ASSETS[kind].hatY, 0.04]);
  return body;
}

function base(model: ToonModel, kind: ChibiKind): MeshBasicMaterial {
  const geometry = model.own(new CylinderGeometry(0.66, 0.7, 0.065, 64));
  const surface = model.own(new MeshStandardMaterial({
    color: "#d8fff2", emissive: CHIBI_ASSETS[kind].tint,
    emissiveIntensity: 0.12, metalness: 0.28, roughness: 0.28,
    transparent: true, opacity: 0.78,
  }));
  const pedestal = new Mesh(geometry, surface); pedestal.name = "acrylic-base";
  pedestal.position.y = 0.035; pedestal.scale.z = 0.5; model.root.add(pedestal);
  const glow = model.own(new MeshBasicMaterial({ color: CHIBI_ASSETS[kind].tint,
    transparent: true, opacity: 0.12, depthWrite: false, toneMapped: false }));
  const halo = new Mesh(model.own(new CylinderGeometry(0.76, 0.82, 0.008, 64)), glow);
  halo.name = "speech-halo"; halo.position.y = 0.006; halo.scale.z = 0.5;
  model.root.add(halo); return glow;
}

/** Async decoding never transfers ownership until a complete rig is returned. */
export async function loadChibiRig(kind: ChibiKind): Promise<CharacterRig> {
  const model = new ToonModel();
  try {
    const texture = model.own(new Texture()); texture.colorSpace = SRGBColorSpace;
    await loadPng(texture, CHIBI_ASSETS[kind].url);
    const body = artwork(model, texture, kind); const glow = base(model, kind);
    const scene = model.root; scene.name = `chibi-${kind}`;
    scene.userData.chibi = kind;
    let disposed = false;
    return { scene,
      apply(state, timeMs) {
        if (disposed) return;
        applyChibiMotion(body, glow, state, timeMs); scene.updateMatrixWorld(true);
      },
      dispose() {
        if (disposed) return;
        disposed = true; model.dispose(); texture.image = null;
      },
    };
  } catch (error: unknown) { model.dispose(); throw error; }
}

/** The base remains on the table; the artwork faces each explicit camera pose. */
export function faceChibiCamera(rig: CharacterRig, camera: PerspectiveCamera): void {
  const facing = rig.scene.getObjectByName("chibi-facing");
  if (facing !== undefined) facing.quaternion.copy(camera.quaternion);
}
