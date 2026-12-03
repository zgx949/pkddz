/** FR-STG-04: six deterministic procedural effects; no random particles or timers. */
import {
  Group, Mesh, MeshBasicMaterial,
  type BufferGeometry, type Material,
} from "three";
import type { FxName } from "../../shared/types";
import type { StageState } from "../../timeline/state";
import { effectGeometry } from "./effect-shapes";

export const EFFECTS = [
  "bomb", "rocket", "plane", "spring", "alert_two", "alert_one",
] as const satisfies readonly FxName[];
/** One object per clip preserves overlapping same-name effects. */
export function createEffect(name: FxName): Group {
  const group = new Group(); group.name = name;
  const geometry = effectGeometry(name);
  let material: MeshBasicMaterial | undefined;
  try {
    material = new MeshBasicMaterial({ vertexColors: true });
    group.add(new Mesh(geometry, material));
  } catch (error: unknown) { geometry.dispose(); material?.dispose(); throw error; }
  return group;
}

/** Release an owned effect subtree once, including materials shared by its meshes. */
export function disposeEffects(root: Group): void {
  const resources = new Set<BufferGeometry | Material>();
  root.traverse((object) => {
    if (!(object instanceof Mesh)) return;
    resources.add(object.geometry);
    const materials = [object.material].flat();
    materials.forEach((material) => resources.add(material));
  });
  resources.forEach((resource) => resource.dispose());
  root.clear();
}

function sampleEffect(group: Group, progress: number): void {
  const name = group.name as FxName;
  const pulse = Math.sin(Math.PI * progress);
  // Ground effects use the low foreground lane, below the artwork's face band.
  group.position.set(0, 1.72, 1.65);
  group.rotation.set(0, 0, 0);
  group.scale.setScalar(0.44 + pulse * 0.2);
  if (name === "bomb") {
    group.position.set(-4.4, 2.1, 1.65);
    group.rotation.z = Math.sin(progress * Math.PI * 6) * 0.1;
  }
  if (name === "rocket") {
    group.position.x = 4.65; group.position.y += progress * 1.6;
    group.scale.setScalar(0.52);
  }
  if (name === "plane") {
    // The overhead lane clears both HUD text and all five views' artwork.
    group.position.set(-4.2 + progress * 8.4, 6.82, -4.7);
    group.scale.setScalar(0.52);
    group.rotation.y = -0.25; group.rotation.z = 0.12; }
  if (name === "spring") {
    group.position.set(4.65, 2.4, 1.65);
    group.scale.y = 0.45 + pulse * 0.25;
  }
  if (name === "alert_two") group.scale.setScalar(0.55 + pulse * 0.12);
  if (name === "alert_one") group.scale.setScalar(0.55 + pulse * 0.2);
  group.visible = true;
}

/** Recreate only on active-clip identity changes; caller disposes removed objects. */
export function applyEffects(
  root: Group, state: Pick<StageState, "effects">, dispose: (group: Group) => void,
): void {
  const active = new Set(state.effects.map((effect) => effect.clip.id));
  [...root.children].forEach((child) => {
    if (active.has(child.userData.clipId as string)) return;
    root.remove(child); dispose(child as Group);
  });
  state.effects.forEach((effect) => {
    let object = root.children.find((child) =>
      child.userData.clipId === effect.clip.id);
    if (object === undefined) {
      object = createEffect(effect.clip.payload.fx);
      object.userData.clipId = effect.clip.id; root.add(object);
    }
    sampleEffect(object as Group, effect.progress);
  });
}
