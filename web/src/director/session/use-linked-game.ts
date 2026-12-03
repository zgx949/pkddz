import { useEffect, useRef, useState } from "react";
import type { DirectorSnapshot } from "../editor/model";
import type { DirectorController } from "./controller";

export function useLinkedGame(state: DirectorSnapshot, controller: DirectorController) {
  const [linked] = useState(() => {
    const value = new URLSearchParams(window.location.search).get("game_id") ?? "";
    return /^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/.test(value) ? value : "";
  });
  const loaded = useRef(false);
  useEffect(() => {
    if (!loaded.current && linked && state.games.some((game) => game.id === linked) && !state.busy) {
      loaded.current = true;
      void controller.load(linked);
    }
  }, [state.games, state.busy, linked, controller]);
  return linked;
}
