// @vitest-environment node
import { readFileSync } from "node:fs";
import { expect, it } from "vitest";
import { validBidWave } from "./bid-media";
function bytes(name: string): ArrayBuffer {
  const data = readFileSync(`src/stage/audio/assets/bid-${name}.wav`);
  return Uint8Array.from(data).buffer;
}
it.each(["call", "no-call", "rob", "no-rob"])(
  "validates short 16-bit PCM for %s", (name) => {
    const data = bytes(name);
    expect(validBidWave(data)).toBe(true);
    expect(data.byteLength).toBeLessThanOrEqual(27884);
  });
it.each(["empty", "header", "float", "stereo", "rate", "align",
  "oversized", "truncated"])(
  "rejects malformed WAV: %s", (damage) => {
    let data = bytes("call");
    const view = new DataView(data);
    if (damage === "empty") data = new ArrayBuffer(0);
    if (damage === "header") view.setUint8(0, 0);
    if (damage === "float") view.setUint16(20, 3, true);
    if (damage === "stereo") view.setUint16(22, 2, true);
    if (damage === "rate") view.setUint32(28, 1, true);
    if (damage === "align") view.setUint16(32, 4, true);
    if (damage === "oversized") data = new ArrayBuffer(65537);
    if (damage === "truncated") data = data.slice(0, data.byteLength - 1);
    expect(validBidWave(data)).toBe(false);
  });
