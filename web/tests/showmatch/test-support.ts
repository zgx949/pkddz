/** Public S2 samples and injected boundary doubles, with no real service writes. */
import { vi } from "vitest";
import { showmatch_live, showmatch_status } from "../../src/shared/contract-samples";
import { showmatch_locked } from "../../src/shared/contract-samples";
import type { ShowmatchLive, ShowmatchStatus } from "../../src/shared/types";
import { status } from "../arena/test-support";
import type { ShowmatchApi } from "../../src/api/showmatch/api";
export { deferred, settled, json } from "../arena/test-support";
export function live(update: Partial<ShowmatchLive> = {}): ShowmatchLive {
  return { ...structuredClone(showmatch_live), ...update };
}
export function lockedLive(): ShowmatchLive {
  const timeline = structuredClone(showmatch_locked);
  const bid = timeline.segments[0];
  const terminal = bid.clips.filter((clip) => clip.track === "bid.overlay").at(-1)!;
  return live({ timeline, phase: "bid", play_view: null, bid_view: terminal.payload,
    cursor: { journal_seq: terminal.source.seq, engine_seq: null } });
}
export function receipt(update: Partial<ShowmatchStatus> = {}): ShowmatchStatus {
  return { ...structuredClone(showmatch_status), ...update };
}
export function api(): ShowmatchApi {
  return {
    status: vi.fn(async () => ({ enabled: true as const, active: null })),
    config: vi.fn(async () => status()),
    budget: vi.fn(async (input) => status(input)),
    reconcile: vi.fn(async () => status()),
    live: vi.fn(async () => live()),
    create: vi.fn(async () => receipt()),
    control: vi.fn(async () => receipt({ status: "paused" })),
  };
}
