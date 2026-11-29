/** FR-STG-04: six deterministic procedural effects; no random particles or timers. */
import {
  ConeGeometry, Group, Mesh, MeshBasicMaterial, TorusGeometry,
  type BufferGeometry, type Material,
} from "three";
import type { FxName } from "../../shared/types";
import type { StageState } from "../../timeline/state";

export const EFFECTS = [
  "bomb", "rocket", "plane", "spring", "alert_two", "alert_one",
] as const satisfies readonly FxName[];
const COLORS: Record<FxName, string> = {
  bomb: "#ffb854", rocket: "#f78283", plane: "#76d9eb", spring: "#a8efaa",
  alert_two: "#ffe39c", alert_one: "#ff7771",
};

/** One object per clip preserves overlapping same-name effects. */
export function createEffect(name: FxName): Group {
  const group = new Group(); group.name = name;
  const material = new MeshBasicMaterial({ color: COLORS[name], transparent: true,
    depthWrite: false, opacity: 0.8 });
  const geometry = new TorusGeometry(0.6, 0.05, 8, 40);
  if (name === "rocket" || name === "plane") {
    const projectile = new Mesh(new ConeGeometry(0.24, 0.9, 4), material);
    projectile.rotation.z = -Math.PI / 2; group.add(projectile);
  }
  const ring = new Mesh(geometry, material); group.add(ring);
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
  group.position.set(0, 2.2, 1.2);
  group.rotation.set(0, 0, progress * Math.PI * 2);
  group.scale.setScalar(0.6 + progress * 2.5);
  if (name === "rocket") group.position.y += progress * 4;
  if (name === "plane") group.position.x = -5 + progress * 10;
  if (name === "spring") group.scale.y = 1 + pulse * 2;
  if (name === "alert_two") group.scale.setScalar(1 + pulse * 0.3);
  if (name === "alert_one") group.scale.setScalar(1 + pulse * 0.8);
  group.visible = true;
}

/** Recreate only on active-clip identity changes; caller disposes removed objects. */
export function applyEffects(
  root: Group, state: StageState, dispose: (group: Group) => void,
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
