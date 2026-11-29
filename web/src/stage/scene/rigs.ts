/** Seat metadata selects an explicitly configured model; default is procedural. */
import type { SeatPresentation } from "../../shared/types";
import type { Immutable } from "../../timeline/state";
import { createPlaceholder, type CharacterRig } from "./placeholder";
import { loadVrm, type VrmCatalog } from "./vrm";

/** Partial failures release all allocations, including late asynchronous loads. */
export async function loadRigs(
  seats: readonly Immutable<SeatPresentation>[], catalog: VrmCatalog, origin: string,
): Promise<CharacterRig[]> {
  const results = await Promise.allSettled(seats.map((seat) => {
    if (Object.hasOwn(catalog, seat.character)) {
      return loadVrm(catalog[seat.character]!, origin);
    }
    return Promise.resolve(createPlaceholder(seat.seat));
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
