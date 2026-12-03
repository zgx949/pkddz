/** Colored solid effect geometry, merged to one explicitly owned GPU allocation. */
import {
  BoxGeometry, BufferGeometry, Color, ConeGeometry, CylinderGeometry,
  Float32BufferAttribute, SphereGeometry,
} from "three";
import { mergeGeometries } from "three/addons/utils/BufferGeometryUtils.js";
import type { FxName } from "../../shared/types";
import type { Point } from "../characters/toon";

interface Solid {
  geometry: BufferGeometry;
  color: string;
  at: Point;
  size: Point;
  rotation?: Point;
}
type Own = (geometry: BufferGeometry) => BufferGeometry;

function prepared(solid: Solid): BufferGeometry {
  const geometry = solid.geometry.toNonIndexed();
  try {
  geometry.scale(...solid.size);
  if (solid.rotation !== undefined) {
    geometry.rotateX(solid.rotation[0]); geometry.rotateY(solid.rotation[1]);
    geometry.rotateZ(solid.rotation[2]);
  }
  geometry.translate(...solid.at);
  const color = new Color(solid.color);
  const colors = Array.from({ length: geometry.getAttribute("position").count },
    () => color.toArray()).flat();
  geometry.setAttribute("color", new Float32BufferAttribute(colors, 3));
  return geometry;
  } catch (error: unknown) { geometry.dispose(); throw error; }
}

function orb(own: Own, at: Point, size: Point, color: string): Solid {
  return { geometry: own(new SphereGeometry(1, 20, 16)), at, size, color };
}

function bomb(own: Own): Solid[] {
  return [orb(own, [0, 0, 0], [0.48, 0.48, 0.48], "#273948"),
    { geometry: own(new CylinderGeometry(0.06, 0.06, 0.3, 8)),
      at: [0.12, 0.54, 0], size: [1, 1, 1], color: "#d4ac71",
      rotation: [0, 0, -0.45] },
    orb(own, [0.2, 0.72, 0], [0.15, 0.15, 0.15], "#ffb74e"),
    ...Array.from({ length: 8 }, (_, index) => burst(own, index))];
}

function burst(own: Own, index: number): Solid {
  const angle = index * Math.PI / 4;
  return { geometry: own(new ConeGeometry(0.09, 0.38, 4)), color: "#ffd57e",
    at: [Math.sin(angle) * 0.82, Math.cos(angle) * 0.82, -0.15],
    size: [1, 1, 1], rotation: [0, 0, -angle] };
}

function rocket(own: Own): Solid[] {
  return [orb(own, [0, 0, 0], [0.24, 0.65, 0.24], "#f7edda"),
    { geometry: own(new ConeGeometry(0.245, 0.4, 24)), color: "#e86657",
      at: [0, 0.65, 0], size: [1, 1, 1] },
    orb(own, [0, 0.2, 0.23], [0.13, 0.13, 0.04], "#368fa6"),
    orb(own, [0, -0.84, 0], [0.15, 0.36, 0.15], "#ffba57"),
    orb(own, [-0.26, -0.4, 0], [0.13, 0.28, 0.13], "#e86657"),
    orb(own, [0.26, -0.4, 0], [0.13, 0.28, 0.13], "#e86657")];
}

function plane(own: Own): Solid[] {
  return [orb(own, [0, 0, 0], [0.9, 0.14, 0.17], "#d8f7f5"),
    orb(own, [0.3, 0.1, 0], [0.25, 0.1, 0.13], "#367b99"),
    orb(own, [-0.1, -0.02, 0], [0.27, 0.035, 0.85], "#63bbcf"),
    orb(own, [-0.65, 0.08, 0], [0.15, 0.25, 0.07], "#edb55a"),
    orb(own, [-0.65, 0, 0], [0.17, 0.035, 0.36], "#63bbcf")];
}

function spring(own: Own): Solid[] {
  const petals = Array.from({ length: 8 }, (_, index) => {
    const angle = index * Math.PI / 4;
    return orb(own, [Math.sin(angle) * 0.46, Math.cos(angle) * 0.46, 0],
      [0.21, 0.21, 0.08], "#ffe5a1");
  });
  return [orb(own, [0, -0.65, 0], [0.05, 0.65, 0.05], "#67bd84"),
    orb(own, [-0.23, -0.72, 0], [0.3, 0.1, 0.08], "#67bd84"),
    ...petals, orb(own, [0, 0, 0.06], [0.29, 0.29, 0.12], "#efa352")];
}

function alert(own: Own, count: number): Solid[] {
  const cards = Array.from({ length: count }, (_, index) => ({
    geometry: own(new BoxGeometry(0.42, 0.62, 0.045)),
    at: [index * 0.32 - 0.16, 0, 0],
    size: [1, 1, 1], color: "#ffedc4",
    rotation: [0, 0, -0.15 + index * 0.3],
  } satisfies Solid));
  return [...cards, orb(own, [0.43, 0.16, 0.12], [0.045, 0.2, 0.045], "#f06c52"),
    orb(own, [0.43, -0.16, 0.12], [0.055, 0.055, 0.045], "#f06c52")];
}

const SHAPES = { bomb, rocket, plane, spring,
  alert_two: (own: Own) => alert(own, 2), alert_one: (own: Own) => alert(own, 1) };

export function effectGeometry(name: FxName): BufferGeometry {
  const parts: BufferGeometry[] = [];
  const sources: BufferGeometry[] = [];
  try {
    const solids = SHAPES[name]((geometry) => {
      sources.push(geometry); return geometry;
    });
    solids.forEach((solid) => parts.push(prepared(solid)));
    const geometry = mergeGeometries(parts);
    if (geometry === null) throw new TypeError("Incompatible effect geometry");
    return geometry;
  } finally {
    sources.forEach((source) => source.dispose());
    parts.forEach((part) => part.dispose());
  }
}
