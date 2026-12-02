import { useEffect, useState } from "react";
import { inspectionApi, InspectionError, type InspectionApi } from "./inspection-api";
/** Classic live wire has no per-seat model IDs. Read actual calls, never infer
 * an existing game's model from the editable configuration for the next game. */
export function useGameModels(game: string | null, running: boolean, api: InspectionApi = inspectionApi) {
  const [models, setModels] = useState<Record<number, string>>({});
  useEffect(() => {
    setModels({});
    const abort = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let cursor = 0;
    if (game) {
      const poll = async () => {
        try {
          const page = await api.calls(game, cursor, abort.signal);
          if (abort.signal.aborted) return;
          cursor = page.next_after_id;
          const update = Object.fromEntries(page.items.filter((call) => call.model_id)
            .map((call) => [call.physical_seat ?? call.seat, call.model_id!]));
          if (Object.keys(update).length) setModels((previous) => ({ ...previous, ...update }));
          if (page.has_more || running) timer = setTimeout(poll, page.has_more ? 0 : 2000);
        } catch (error) {
          if (!abort.signal.aborted && running && !(error instanceof InspectionError && error.status === 404)) timer = setTimeout(poll, 2000);
        }
      };
      void poll();
    }
    return () => { abort.abort(); clearTimeout(timer); };
  }, [api, game, running]);
  return models;
}
