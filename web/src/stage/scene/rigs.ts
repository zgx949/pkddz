/** Explicit catalogs precede exact chibi identities, then the original fallback. */
import type { SeatPresentation } from "../../shared/types";
import type { Immutable } from "../../timeline/state";
import { createPlaceholder, type CharacterRig } from "./placeholder";
import { loadVrm, type VrmCatalog } from "./vrm";
import { chibiFor } from "./chibi-assets";
import { loadChibiRig } from "./chibi";

/** Partial failures release all allocations, including late asynchronous loads. */
export async function loadRigs(
  seats: readonly Immutable<SeatPresentation>[], catalog: VrmCatalog, origin: string,
): Promise<CharacterRig[]> {
  let stopped: { reason: unknown } | null = null;
  const results = await Promise.allSettled(seats.map((seat) => {
    // Preserve sync short-circuiting while settling every already-started load.
    if (stopped !== null) return Promise.reject(stopped.reason);
    try {
      if (Object.hasOwn(catalog, seat.character)) {
        return loadVrm(catalog[seat.character]!, origin);
      }
      const kind = chibiFor(seat);
      if (kind !== null) return loadChibiRig(kind);
      return Promise.resolve(createPlaceholder(seat.seat));
    } catch (reason: unknown) {
      stopped = { reason };
      return Promise.reject(reason);
    }
  }));
  const rigs: CharacterRig[] = [];
  const failures = results.filter((result) => result.status === "rejected");
  results.forEach((result) => {
    if (result.status === "fulfilled") rigs.push(result.value);
  });
  if (failures.length > 0) {
    rigs.forEach((rig) => rig.dispose());
    const security = failures.find((result) => result.reason instanceof DOMException
      && result.reason.name === "SecurityError");
    throw (security ?? failures[0])!.reason;
  }
  return rigs;
}
