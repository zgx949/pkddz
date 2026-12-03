/** One animation frame loop, separate from the service's pause/resume commands. */
import { useEffect, useState, useSyncExternalStore } from "react";
import type { Timeline } from "../../shared/types";
import { ArenaPlayback } from "./playback";

export function usePlayback(
  timeline: Timeline | null, createdGameId: string | null = null,
) {
  const [playback] = useState(() => new ArenaPlayback());
  const view = useSyncExternalStore(playback.subscribe, playback.getSnapshot);
  useEffect(() => {
    playback.accept(timeline, { fromStart: timeline?.game_id === createdGameId });
  }, [playback, timeline, createdGameId]);
  useEffect(() => {
    let handle = 0;
    function frame() {
      playback.tick();
      handle = requestAnimationFrame(frame);
    }
    handle = requestAnimationFrame(frame);
    return () => cancelAnimationFrame(handle);
  }, [playback]);
  return { view, playback };
}
