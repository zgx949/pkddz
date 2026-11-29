/** Public S2 samples and injected boundary doubles, with no real service writes. */
import { vi } from "vitest";
import { showmatch_live, showmatch_status } from "../../shared/contract-samples";
import type { ShowmatchLive, ShowmatchStatus } from "../../shared/types";
import { status } from "../test-support";
import type { ShowmatchApi } from "./api";
export { deferred, settled, json } from "../test-support";
export function live(update: Partial<ShowmatchLive> = {}): ShowmatchLive {
  return { ...structuredClone(showmatch_live), ...update };
}
export function receipt(update: Partial<ShowmatchStatus> = {}): ShowmatchStatus {
  return { ...structuredClone(showmatch_status), ...update };
}
export function api(): ShowmatchApi {
  return {
    status: vi.fn(async () => ({ enabled: true as const, active: null })),
    config: vi.fn(async () => status()),
    live: vi.fn(async () => live()),
    create: vi.fn(async () => receipt()),
    control: vi.fn(async () => receipt({ status: "paused" })),
  };
}
