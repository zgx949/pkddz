/** React lifecycle owns a single controller, including StrictMode cleanup. */
import { useEffect, useMemo, useSyncExternalStore } from "react";
import { createArenaApi } from "../../api/arena/api";
import { ArenaController } from "./controller";
import type { ArenaApi } from "./types";

export function useArena(api?: ArenaApi) {
  const controller = useMemo(() => new ArenaController(api ?? createArenaApi()), [api]);
  const snapshot = useSyncExternalStore(controller.subscribe, controller.getSnapshot);
  useEffect(() => {
    controller.start();
    return controller.stop;
  }, [controller]);
  return { snapshot, controller };
}
