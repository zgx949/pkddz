/** R3F composition with an explicit error return to the outer renderer owner. */
import { useLayoutEffect, useRef } from "react";
import { useThree } from "@react-three/fiber";
import { Group, PerspectiveCamera } from "three";
import type { CameraPreset, SeatPresentation } from "../../shared/types";
import type { Immutable, StageState } from "../../timeline/state";
import { applyCamera } from "./camera";
import { sceneFrame, type SceneFrame } from "./frame";
import { faceChibiCamera } from "../characters/chibi";
import { applyEffects, disposeEffects } from "../environment/effects";
import { SEAT_POSITIONS, type CharacterRig } from "../characters/placeholder";
import type { SceneAssets } from "./scene-assets";

export interface FrameSubmitter {
  submit(state: StageState | SceneFrame, override: CameraPreset | null): void;
}
interface StudioProps {
  rigs: readonly CharacterRig[];
  seats: readonly Immutable<SeatPresentation>[];
  ready: (submitter: FrameSubmitter) => void;
  assets?: SceneAssets;
  onError?: (error: unknown) => void;
}

function Backdrop() {
  return <>
    <color attach="background" args={["#0b2826"]} />
    <ambientLight intensity={0.65} />
    <directionalLight position={[-3, 7, 5]} intensity={2.2} color="#fff0cf" />
    <directionalLight position={[5, 3, -4]} intensity={0.75} color="#74c8d6" />
  </>;
}

function Cast({ rigs, seats }: Pick<StudioProps, "rigs" | "seats">) {
  return rigs.map((rig, index) => <group key={seats[index]!.seat}
    position={[...SEAT_POSITIONS[seats[index]!.seat]]}>
    <primitive object={rig.scene} dispose={null} />
  </group>);
}

/** Layout failures clean their local owner, then notify the owning React root. */
export function Studio({ rigs, seats, ready, assets, onError }: StudioProps) {
  const { gl, scene, camera } = useThree();
  const effects = useRef<Group>(null);
  useLayoutEffect(() => {
    const ownedEffects = effects.current!;
    const indices = seats.map((seat) => seat.seat);
    let active = true;
    const release = () => {
      active = false; disposeEffects(ownedEffects); assets?.dispose();
    };
    try {
    if (!(camera instanceof PerspectiveCamera)) {
      throw new TypeError("Expected perspective camera");
    }
    ready({ submit(input, override) {
      if (!active) return;
      const state = sceneFrame(input);
      applyCamera(camera, state.camera, override);
      rigs.forEach((rig, index) => {
        rig.apply(state.characters[seats[index]!.seat], state.timeMs);
        faceChibiCamera(rig, camera);
      });
      assets?.decorations.apply(state, indices);
      applyEffects(ownedEffects, state, disposeEffects);
      scene.updateMatrixWorld(true);
      gl.render(scene, camera);
      // __seek returns only after GPU submission; no local R3F clock or queued rAF.
      gl.getContext().finish();
      gl.domElement.dataset.frameMs = String(state.timeMs);
      gl.domElement.dataset.camera = override ?? state.camera.preset;
    } });
    } catch (error: unknown) { release(); onError?.(error); }
    return release;
  }, [assets, camera, gl, onError, ready, rigs, scene, seats]);
  return <>
    <Backdrop />
    {assets && <primitive object={assets.furniture} dispose={null} />}
    <Cast rigs={rigs} seats={seats} />
    <group ref={effects} />
  </>;
}
