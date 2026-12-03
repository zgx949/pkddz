// @vitest-environment node
import { readFileSync } from "node:fs";
import { expect, it, vi } from "vitest";
import { readShowmatchAudio, validBidWave } from "../../src/audio/bidding/bid-media";
import { bidVoicePath } from "../../src/audio/bidding/bid-voices";

const combinations = [0, 1, 2].flatMap((seat) =>
  ["call", "no_call", "rob", "no_rob"].map((action) => ({ seat, action })));

it.each(combinations)("decodes the exact seat $seat / $action inline voice", async ({ seat, action }) => {
  const fetcher = vi.spyOn(globalThis, "fetch");
  const data = await readShowmatchAudio(bidVoicePath(seat, action),
    new AbortController().signal);
  const original = readFileSync(`src/stage/audio/assets/bid-seat${seat}-${action}.wav`);
  expect(new Uint8Array(data)).toEqual(Uint8Array.from(original));
  expect(validBidWave(data)).toBe(true);
  expect(fetcher).not.toHaveBeenCalled(); fetcher.mockRestore();
});

it.each([-1, 3, 99, NaN, .5])("falls back to physical seat zero for %s", (seat) => {
  expect(bidVoicePath(seat, "call")).toBe("bid:0:call");
});
