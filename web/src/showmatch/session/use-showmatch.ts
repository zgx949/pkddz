/** React owns a controller and one presentation frame loop per mounted surface. */
import { useEffect, useMemo, useState, useSyncExternalStore } from "react";
import type { ShowmatchTimeline } from "../../shared/types";
import { createShowmatchApi, type ShowmatchApi } from "../../api/showmatch/api";
import { ShowmatchController } from "./controller";
import { ShowmatchPlayback } from "../view/playback";
export function useShowmatch(api?: ShowmatchApi) {
  const controller = useMemo(() => new ShowmatchController(
    api ?? createShowmatchApi()), [api]);
  const snapshot = useSyncExternalStore(controller.subscribe, controller.getSnapshot);
  useEffect(() => { controller.start(); return controller.stop; }, [controller]);
  return { snapshot, controller };
}
export function useShowmatchPlayback(timeline: ShowmatchTimeline | null,
  options: { createdGame?: string | null; connected?: boolean } = {}) {
  const [playback] = useState(() => new ShowmatchPlayback());
  const view = useSyncExternalStore(playback.subscribe, playback.getSnapshot);
  useEffect(() => {
    playback.accept(timeline, timeline?.game_id === options.createdGame);
  }, [playback, timeline, options.createdGame]);
  useEffect(() => { playback.connected(options.connected !== false); },
    [playback, options.connected]);
  useEffect(() => {
    let handle = 0;
    const frame = () => { playback.tick(); handle = requestAnimationFrame(frame); };
    handle = requestAnimationFrame(frame);
    return () => cancelAnimationFrame(handle);
  }, [playback]);
  return { view, playback };
}
