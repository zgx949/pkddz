/** Fault injection preserves allocation order and releases every completed owner. */
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { SeatIndex } from "../../src/shared/types";
import { createPlaceholder, type CharacterRig } from "../../src/stage/characters/placeholder";
import { loadRigs } from "../../src/stage/characters/rigs";
import { loadVrm, type VrmCatalog } from "../../src/stage/characters/vrm";
import { sceneTimeline, syntheticVrm } from "./test-support";

vi.mock("../../src/stage/characters/placeholder", async (original) => {
  const source = await original<typeof import("../../src/stage/characters/placeholder")>();
  return { ...source, createPlaceholder: vi.fn(source.createPlaceholder) };
});
vi.mock("../../src/stage/characters/vrm", () => ({ loadVrm: vi.fn() }));
const original = await vi.importActual<typeof import("../../src/stage/characters/placeholder")>("../../src/stage/characters/placeholder");
const faults = new Map<SeatIndex, unknown>();
const owned: CharacterRig[] = [];
const seats = sceneTimeline().seats.map((seat) => ({
  ...seat, character: `model-${seat.seat}`,
}));

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
}

function allocate(seat: SeatIndex): CharacterRig {
  const rig = original.createPlaceholder(seat);
  vi.spyOn(rig, "dispose"); owned.push(rig);
  return rig;
}

function catalog(indices: readonly SeatIndex[]): VrmCatalog {
  const { motions } = syntheticVrm();
  return Object.fromEntries(indices.map((seat) => [seats[seat]!.character,
    { url: `/media/synthetic-${seat}.vrm`, motions }]));
}

beforeEach(() => {
  faults.clear(); owned.length = 0;
  vi.mocked(loadVrm).mockReset();
  vi.mocked(createPlaceholder).mockReset().mockImplementation((seat) => {
    if (faults.has(seat)) throw faults.get(seat);
    return allocate(seat);
  });
});

describe("per-seat allocation ownership", () => {
  it.each([0, 1, 2] as const)("releases prefix on seat %s failure", async (seat) => {
    const error = new Error(`synchronous constructor ${seat}`);
    faults.set(seat, error);
    await expect(loadRigs(seats, {}, "http://localhost")).rejects.toBe(error);
    expect(owned).toHaveLength(seat);
    expect(createPlaceholder).toHaveBeenCalledTimes(seat + 1);
    owned.forEach((rig) => expect(rig.dispose).toHaveBeenCalledOnce());
  });

  it("waits for earlier async success after a later synchronous fault", async () => {
    const late = deferred<CharacterRig>();
    const error = new Error("synchronous seat 1"); faults.set(1, error);
    vi.mocked(loadVrm).mockReturnValue(late.promise);
    let rejected = false;
    const result = loadRigs(seats, catalog([0]), "http://localhost")
      .catch((reason: unknown) => { rejected = true; return reason; });
    await Promise.resolve(); expect(rejected).toBe(false);
    const rig = allocate(0); late.resolve(rig);
    expect(await result).toBe(error);
    expect(owned).toHaveLength(1); expect(rig.dispose).toHaveBeenCalledOnce();
    expect(createPlaceholder).toHaveBeenCalledTimes(1);
  });

  it("releases later fulfilled seats after an asynchronous failure", async () => {
    const error = new Error("async seat 0");
    vi.mocked(loadVrm).mockRejectedValue(error);
    await expect(loadRigs(seats, catalog([0]), "http://localhost")).rejects.toBe(error);
    expect(owned).toHaveLength(2);
    owned.forEach((rig) => expect(rig.dispose).toHaveBeenCalledOnce());
  });

  it("retains SecurityError priority while waiting for all async owners", async () => {
    const late = deferred<CharacterRig>();
    const ordinary = new Error("first model failed");
    const security = new DOMException("third model rejected", "SecurityError");
    vi.mocked(loadVrm).mockRejectedValueOnce(ordinary)
      .mockReturnValueOnce(late.promise).mockRejectedValueOnce(security);
    let rejected = false;
    const result = loadRigs(seats, catalog([0, 1, 2]), "http://localhost")
      .catch((reason: unknown) => { rejected = true; return reason; });
    await Promise.resolve(); expect(rejected).toBe(false);
    const rig = allocate(1); late.resolve(rig);
    expect(await result).toBe(security); expect(loadVrm).toHaveBeenCalledTimes(3);
    expect(rig.dispose).toHaveBeenCalledOnce();
  });
});
