/** Checked-in public backend output; regenerate only in explicit test preparation. */
import { readFileSync } from "node:fs";
import type { Event, OverlayPayload, Timeline } from "../../src/shared/types";

export interface BackendSample {
  timeline: Timeline;
  folds: Record<string, OverlayPayload>;
  events: Event[];
  event_sha256: string;
}

export const samples = JSON.parse(readFileSync(
  new URL("./fixtures/backend-samples.json", import.meta.url), "utf8",
)) as Record<string, BackendSample>;

/** Fail a missing test case immediately, without hiding it behind a non-null cast. */
export function sample(name: string): BackendSample {
  const value = samples[name];
  if (value === undefined) throw new Error(`Missing backend sample: ${name}`);
  return value;
}

/** Copy mutable JSON input for isolation/invalid-data probes. */
export function timelineCopy(name = "base"): Timeline {
  return JSON.parse(JSON.stringify(sample(name).timeline)) as Timeline;
}

/** Mulberry-style integer LCG: fixed seed, no platform random/time dependency. */
export function seekTimes(duration: number): number[] {
  let seed = 0x29ac10;
  return Array.from({ length: 80 }, () => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return Math.floor((seed / 0x100000000) * (duration + 1));
  });
}
