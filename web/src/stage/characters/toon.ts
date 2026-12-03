/** Owned, three-band cel surfaces and back-face outlines for original geometry. */
import {
  BackSide, BufferGeometry, Color, DataTexture, Group, Mesh, MeshBasicMaterial,
  MeshToonMaterial, NearestFilter, RedFormat, SphereGeometry, TorusGeometry,
  UnsignedByteType, type Material, type Texture,
} from "three";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";

export type Point = readonly [number, number, number];
export interface Part {
  name: string;
  at: Point;
  size: Point;
  color: string;
  rotation?: Point;
  tube?: number;
}

/** Each builder owns every allocation, including unused/partially built resources. */
export class ToonModel {
  readonly root = new Group();
  private readonly resources = new Set<BufferGeometry | Material | Texture>();
  private readonly surfaces = new Map<string, MeshToonMaterial>();
  private readonly gradient: DataTexture;
  private readonly outline: MeshBasicMaterial;
  private readonly sphere: SphereGeometry;
  private readonly rounded: RoundedBoxGeometry;
  private disposed = false;

  constructor() {
    try {
    this.gradient = this.own(new DataTexture(
      new Uint8Array([65, 155, 255]), 3, 1, RedFormat, UnsignedByteType,
    ));
    this.gradient.minFilter = NearestFilter;
    this.gradient.magFilter = NearestFilter;
    this.gradient.generateMipmaps = false;
    this.gradient.needsUpdate = true;
    this.outline = this.own(new MeshBasicMaterial({
      color: "#132a36", side: BackSide,
    }));
    this.sphere = this.own(new SphereGeometry(1, 48, 36));
    this.rounded = this.own(new RoundedBoxGeometry(2, 2, 2, 3, 0.3));
    } catch (error: unknown) { this.dispose(); throw error; }
  }

  own<T extends BufferGeometry | Material | Texture>(resource: T): T {
    this.resources.add(resource);
    return resource;
  }

  surface(color: string): MeshToonMaterial {
    let material = this.surfaces.get(color);
    if (material === undefined) {
      material = this.own(new MeshToonMaterial({
        color: new Color(color), gradientMap: this.gradient,
      }));
      this.surfaces.set(color, material);
    }
    return material;
  }

  shape(parent: Group, geometry: BufferGeometry, part: Part): Group {
    const group = new Group(); group.name = part.name;
    group.position.fromArray(part.at); group.scale.fromArray(part.size);
    if (part.rotation !== undefined) group.rotation.fromArray([...part.rotation]);
    const mesh = new Mesh(geometry, this.surface(part.color));
    const edge = new Mesh(geometry, this.outline); edge.scale.setScalar(1.035);
    edge.name = "cel-outline"; group.add(mesh, edge); parent.add(group);
    return group;
  }

  orb(parent: Group, part: Part): Group {
    return this.shape(parent, this.sphere, part);
  }

  box(parent: Group, part: Part): Group {
    return this.shape(parent, this.rounded, part);
  }

  ring(parent: Group, part: Part): Group {
    const geometry = this.own(new TorusGeometry(1, part.tube ?? 0.075, 10, 64));
    return this.shape(parent, geometry, part);
  }

  pivot(parent: Group, name: string, at: Point): Group {
    const pivot = new Group(); pivot.name = name; pivot.position.fromArray(at);
    parent.add(pivot); return pivot;
  }

  /** Deduplication covers geometry, shared palettes, gradient, and outline. */
  dispose(): void {
    if (this.disposed) return;
    this.disposed = true;
    this.resources.forEach((resource) => resource.dispose());
    this.resources.clear(); this.root.clear();
  }
}
