/** HTML sibling background; does not own sync, evaluation, clock, or __seek. */
import { useLayoutEffect, useMemo, useRef } from "react";
import type { CameraPreset, SeatPresentation } from "../../shared/types";
import type { Immutable, StageState } from "../../timeline/state";
import type { SceneFrame } from "./frame";
import { useStudio } from "./use-studio";
import type { VrmCatalog } from "../characters/vrm";
import "./scene.css";

const EMPTY_CATALOG: VrmCatalog = Object.freeze({});
export interface SceneProps {
  state: StageState | SceneFrame;
  seats: readonly Immutable<SeatPresentation>[];
  cameraOverride: CameraPreset | null;
  catalog: VrmCatalog;
}

function ActiveScene({ state, seats, cameraOverride, catalog }: SceneProps) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const initial = useRef({ seats, catalog }).current;
  const { submitter, failed, fail } = useStudio(canvas, initial.seats, initial.catalog);
  useLayoutEffect(() => {
    if (submitter === null || failed) return;
    try { submitter.submit(state, cameraOverride); }
    catch (failure: unknown) { fail(failure); }
  }, [cameraOverride, fail, failed, state, submitter]);
  if (failed) return null;
  return <div className="stage-scene-layer scene-layer" data-ready={submitter !== null}
    aria-hidden="true"><canvas ref={canvas} width={1920} height={1080} /></div>;
}

/** Missing timeline or unavailable WebGL leaves the exact original 2D presentation. */
export function SceneBackground({
  state, seats, cameraOverride = null, catalog = EMPTY_CATALOG,
}: {
  state: StageState | SceneFrame | null | undefined;
  seats: readonly Immutable<SeatPresentation>[] | null | undefined;
  cameraOverride?: CameraPreset | null;
  catalog?: VrmCatalog;
}) {
  const configuration = useMemo(() =>
    JSON.stringify({ seats, catalog }), [seats, catalog]);
  if (state == null || seats == null) return null;
  return <ActiveScene key={configuration} state={state} seats={seats} catalog={catalog}
    cameraOverride={cameraOverride} />;
}
