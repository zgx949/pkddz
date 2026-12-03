/** Hook/renderer substitutes exercise Studio's real ownership setup and teardown. */
import { describe, expect, it, vi } from "vitest";
import {
  BoxGeometry, Group, Mesh, MeshBasicMaterial, PerspectiveCamera, Scene,
  type BufferGeometry, type Material,
} from "three";
import { evaluate } from "../../src/timeline/evaluate";
import { Studio, type FrameSubmitter } from "../../src/stage/render/Studio";
import { createEffect, disposeEffects, EFFECTS } from "../../src/stage/environment/effects";
import { createPlaceholder } from "../../src/stage/characters/placeholder";
import { sceneTimeline } from "./test-support";

const hooks = vi.hoisted(() => ({
  layout: vi.fn(), ref: vi.fn(), three: vi.fn(),
}));
vi.mock("react", async (original) => ({
  ...await original<typeof import("react")>(),
  useLayoutEffect: hooks.layout, useRef: hooks.ref,
}));
vi.mock("@react-three/fiber", () => ({ useThree: hooks.three }));
vi.mock("@react-three/drei/core/RoundedBox.js", () => ({ RoundedBox: () => null }));

function mount(ownedEffects = new Group()) {
  const scene = new Scene(); scene.add(ownedEffects);
  const ref: { current: Group | null } = { current: ownedEffects };
  const gl = { render: vi.fn(), getContext: () => ({ finish: vi.fn() }),
    domElement: document.createElement("canvas") };
  hooks.ref.mockReturnValue(ref);
  hooks.three.mockReturnValue({ gl, scene, camera: new PerspectiveCamera() });
  hooks.layout.mockClear();
  const rig = createPlaceholder(0);
  const ready = vi.fn<(frame: FrameSubmitter) => void>();
  Studio({ rigs: [rig], seats: [sceneTimeline().seats[0]], ready });
  const cleanup = hooks.layout.mock.calls[0]![0]() as () => void;
  return { effects: ownedEffects, ref, gl, scene, rig, cleanup,
    frame: ready.mock.calls[0]![0] };
}

function state(time: number) {
  const timeline = sceneTimeline();
  timeline.clips.push({ id: "live-fx", event_seq: 1, track: "fx", start_ms: 0,
    duration_ms: 9000, payload: { fx: "bomb" } });
  return evaluate(timeline, time);
}

function watch(root: Group) {
  const resources = new Set<BufferGeometry | Material>();
  root.traverse((object) => {
    if (!(object instanceof Mesh)) return;
    resources.add(object.geometry);
    [object.material].flat().forEach((material) => resources.add(material));
  });
  return [...resources].map((resource) => vi.spyOn(resource, "dispose"));
}

function unmountCycle() {
  const studio = mount(); studio.frame.submit(state(500), null);
  const foreign = new Mesh(new BoxGeometry(), new MeshBasicMaterial());
  const foreignGroup = new Group().add(foreign); studio.scene.add(foreignGroup);
  const untouched = watch(foreignGroup);
  const released = watch(studio.effects); expect(released).toHaveLength(2);
  studio.ref.current = null; studio.cleanup(); studio.cleanup();
  studio.frame.submit(state(500), null);
  expect(studio.effects.children).toHaveLength(0);
  expect(studio.gl.render).toHaveBeenCalledOnce();
  released.forEach((dispose) => expect(dispose).toHaveBeenCalledOnce());
  untouched.forEach((dispose) => expect(dispose).not.toHaveBeenCalled());
  foreign.geometry.dispose(); foreign.material.dispose(); studio.rig.dispose();
}

describe("Studio owned effect lifetime", () => {
  it("releases active effects exactly once over repeated unmounts", () => {
    [0, 1, 2].forEach(unmountCycle);
  });
  it("does not release expired resources again at teardown", () => {
    const studio = mount(); studio.frame.submit(state(500), null);
    const released = watch(studio.effects);
    studio.frame.submit(state(9000), null); studio.cleanup();
    expect(studio.effects.children).toHaveLength(0);
    released.forEach((dispose) => expect(dispose).toHaveBeenCalledOnce());
    studio.rig.dispose();
  });
  it("invalidates the previous submitter when the owned group is reused", () => {
    const previous = mount(); previous.frame.submit(state(500), null);
    previous.cleanup(); const current = mount(previous.effects);
    current.frame.submit(state(500), null); const released = watch(current.effects);
    previous.frame.submit(state(9000), null);
    expect(current.effects.children).toHaveLength(1);
    released.forEach((dispose) => expect(dispose).not.toHaveBeenCalled());
    current.cleanup(); released.forEach((dispose) =>
      expect(dispose).toHaveBeenCalledOnce());
    previous.rig.dispose(); current.rig.dispose();
  });
  it.each(EFFECTS)("releases shared %s resources only once", (name) => {
    const root = new Group(); root.add(createEffect(name));
    const released = watch(root); disposeEffects(root); disposeEffects(root);
    released.forEach((dispose) => expect(dispose).toHaveBeenCalledOnce());
    expect(root.children).toHaveLength(0);
  });
});
