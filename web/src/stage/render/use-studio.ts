/** Own asynchronous models and the renderer without owning presentation time. */
import { useCallback, useEffect, useState, type RefObject } from "react";
import { flushSync } from "react-dom";
import type { SeatPresentation } from "../../shared/types";
import type { Immutable } from "../../timeline/state";
import type { CharacterRig } from "../characters/placeholder";
import { mountStudio, WebGLUnavailable } from "./renderer";
import { loadRigs } from "../characters/rigs";
import type { FrameSubmitter } from "./Studio";
import type { VrmCatalog } from "../characters/vrm";

function reportFailure(error: unknown): void {
  if (error instanceof DOMException && error.name === "SecurityError") throw error;
  if (error instanceof WebGLUnavailable) return;
  console.error("T32 3D stage unavailable; using original 2D stage", error);
}

/** Configuration changes must remount the owning canvas (SceneBackground's key). */
export function useStudio(
  canvas: RefObject<HTMLCanvasElement>, seats: readonly Immutable<SeatPresentation>[],
  catalog: VrmCatalog,
) {
  const [submitter, setSubmitter] = useState<FrameSubmitter | null>(null);
  const [failed, setFailed] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const fail = useCallback((failure: unknown) => {
    setFailed(true); setError(failure);
  }, []);
  useEffect(() => {
    if (failed) return;
    let active = true; let rigs: CharacterRig[] = [];
    let release = () => {};
    const cleanup = () => {
      release(); release = () => {};
      rigs.forEach((rig) => rig.dispose()); rigs = [];
    };
    const onError = (failure: unknown) => { cleanup(); fail(failure); };
    const lost = () => { if (active) setFailed(true); };
    const element = canvas.current!;
    element.addEventListener("webglcontextlost", lost);
    loadRigs(seats, catalog, window.location.origin).then((loaded) => {
      rigs = loaded;
      if (!active) { rigs.forEach((rig) => rig.dispose()); return; }
      release = mountStudio(element, rigs, seats, (frame) => {
        if (active) setSubmitter(frame);
      }, onError);
    }).catch((failure: unknown) => {
      if (!active) { reportFailure(failure); return; }
      cleanup(); flushSync(() => fail(failure));
    });
    return () => {
      active = false; element.removeEventListener("webglcontextlost", lost);
      cleanup();
    };
  }, [canvas, catalog, fail, failed, seats]);
  useEffect(() => { if (error !== null) reportFailure(error); }, [error]);
  return { submitter, failed, fail };
}
