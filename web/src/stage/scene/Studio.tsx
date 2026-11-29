/** R3F studio composition; all frame changes are driven by the outer frozen state. */
import { useLayoutEffect, useRef } from "react";
import { useThree } from "@react-three/fiber";
import { RoundedBox } from "@react-three/drei/core/RoundedBox.js";
import { Group, PerspectiveCamera } from "three";
import type { CameraPreset, SeatPresentation } from "../../shared/types";
import type { Immutable, StageState } from "../../timeline/state";
import { applyCamera } from "./camera";
import { applyEffects, disposeEffects } from "./effects";
import { SEAT_POSITIONS, type CharacterRig } from "./placeholder";

export interface FrameSubmitter {
  submit(state: StageState, override: CameraPreset | null): void;
}
interface StudioProps {
  rigs: readonly CharacterRig[];
  seats: readonly Immutable<SeatPresentation>[];
  ready: (submitter: FrameSubmitter) => void;
}

function Furniture() {
  return <group>
    <mesh position={[0, -0.12, 0]}>
      <cylinderGeometry args={[8, 8, 0.2, 80]} />
      <meshStandardMaterial color="#102b32" metalness={0.6} roughness={0.35} />
    </mesh>
    <mesh position={[0, 0.04, 0]} rotation={[-Math.PI / 2, 0, 0]}>
      <torusGeometry args={[5.1, 0.025, 8, 100]} />
      <meshBasicMaterial color="#65cac3" />
    </mesh>
    <RoundedBox args={[4.4, 0.22, 2.1]} radius={0.15} position={[0, 1.22, 0.9]}>
      <meshStandardMaterial color="#235e58" metalness={0.15} roughness={0.65} />
    </RoundedBox>
    <mesh position={[0, 0.6, 0.9]}>
      <cylinderGeometry args={[0.6, 0.95, 1.1, 16]} />
      <meshStandardMaterial color="#253b46" metalness={0.7} roughness={0.3} />
    </mesh>
  </group>;
}

function Backdrop() {
  return <group>
    <color attach="background" args={["#07141d"]} />
    <ambientLight intensity={1.1} />
    <directionalLight position={[3, 7, 5]} intensity={2.5} color="#ffe8ca" />
    <pointLight position={[-5, 4, 2]} intensity={50} color="#6ddbe2" />
    <pointLight position={[5, 4, -2]} intensity={60} color="#c8a4ee" />
    <mesh position={[0, 3, -5]}>
      <boxGeometry args={[18, 7, 0.2]} />
      <meshStandardMaterial color="#112d3a" metalness={0.6} roughness={0.45} />
    </mesh>
    {[-6, -3, 0, 3, 6].map((x) => <mesh key={x} position={[x, 2.8, -4.8]}>
      <boxGeometry args={[0.045, 5, 0.06]} />
      <meshBasicMaterial color="#3c8b94" />
    </mesh>)}
    <Furniture />
  </group>;
}

/** Static R3F mount publishes an imperative synchronous frame adapter exactly once. */
export function Studio({ rigs, seats, ready }: StudioProps) {
  const { gl, scene, camera } = useThree();
  const effects = useRef<Group>(null);
  useLayoutEffect(() => {
    if (!(camera instanceof PerspectiveCamera)) {
      throw new TypeError("Expected perspective camera");
    }
    const ownedEffects = effects.current!;
    let active = true;
    ready({ submit(state, override) {
      if (!active) return;
      applyCamera(camera, state.camera, override);
      rigs.forEach((rig, index) => {
        rig.apply(state.characters[seats[index]!.seat], state.timeMs);
      });
      applyEffects(ownedEffects, state, disposeEffects);
      scene.updateMatrixWorld(true);
      gl.render(scene, camera);
      // __seek returns only after GPU submission; no local R3F clock or queued rAF.
      gl.getContext().finish();
      gl.domElement.dataset.frameMs = String(state.timeMs);
      gl.domElement.dataset.camera = override ?? state.camera.preset;
    } });
    return () => { active = false; disposeEffects(ownedEffects); };
  }, [camera, gl, ready, rigs, scene, seats]);
  return <>
    <Backdrop />
    {rigs.map((rig, index) => <group key={seats[index]!.seat}
      position={[...SEAT_POSITIONS[seats[index]!.seat]]}>
      <primitive object={rig.scene} dispose={null} />
    </group>)}
    <group ref={effects} />
  </>;
}
