// @vitest-environment node
import { readFileSync } from "node:fs";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { readShowmatchAudio, validBidWave } from "../../src/audio/bidding/bid-media";
import * as media from "../../src/audio/transport/media";

beforeEach(() => {
  vi.stubGlobal("fetch", vi.fn(() => { throw new Error("Unexpected fetch"); }));
});
afterEach(() => {
  expect(fetch).not.toHaveBeenCalled();
  vi.unstubAllGlobals();
  vi.doUnmock("../../src/stage/audio/assets/bid-seat0-call.wav?inline");
  vi.resetModules();
});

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

function inlineWave(data: ArrayBuffer, mime = "audio/wav"): string {
  return `data:${mime};base64,${Buffer.from(data).toString("base64")}`;
}

async function boundReader(binding: string) {
  vi.resetModules();
  vi.doMock("../../src/stage/audio/assets/bid-seat0-call.wav?inline", () => ({ default: binding }));
  return (await import("../../src/audio/bidding/bid-media")).readShowmatchAudio;
}

it.each([
  ["bid:call", "seat0-call"], ["bid:no_call", "seat0-no_call"],
  ["bid:rob", "seat0-rob"], ["bid:no_rob", "seat0-no_rob"],
])("decodes the real inline asset for %s without fetch", async (key, name) => {
  const data = await readShowmatchAudio(key, new AbortController().signal);
  expect(data).toBeInstanceOf(ArrayBuffer);
  expect(data).toEqual(bytes(name));
  expect(validBidWave(data)).toBe(true);
  expect(data.byteLength).toBeLessThanOrEqual(65536);
});

it.each(["audio/wav", "audio/x-wav", "audio/wave"])(
  "accepts inline WAV MIME %s without fetch", async (mime) => {
    const data = bytes("call");
    const read = await boundReader(inlineWave(data, mime));
    expect(await read("bid:call", new AbortController().signal)).toEqual(data);
  });

it.each([
  "/assets/bid-call.wav", "https://other.test/bid.wav",
  "//other.test/bid.wav", "blob:http://localhost/id",
  "data:audio/mpeg;base64,AAAA", "data:audio/vnd.wave;base64,AAAA",
  "data:text/html;base64,AAAA", "data:audio/wav,RIFF",
  "data:audio/wav;charset=binary;base64,AAAA", " data:audio/wav;base64,AAAA",
])("rejects a non-inline-WAV build binding %s", async (binding) => {
  const read = await boundReader(binding);
  await expect(read("bid:call", new AbortController().signal))
    .rejects.toThrow("Bid asset binding rejected");
});

it("rejects invalid base64 without fetch", async () => {
  const read = await boundReader("data:audio/wav;base64,!!!!");
  await expect(read("bid:call", new AbortController().signal)).rejects.toThrow();
});

it.each([new ArrayBuffer(0), new ArrayBuffer(44), bytes("call").slice(1)])(
  "rejects malformed decoded WAV %# without fetch", async (data) => {
    const read = await boundReader(inlineWave(data));
    await expect(read("bid:call", new AbortController().signal))
      .rejects.toThrow("Bid WAV rejected");
  });

it.each([65537, 65539])("rejects an oversized inline WAV of %i bytes", async (size) => {
  const read = await boundReader(inlineWave(new ArrayBuffer(size)));
  const decoder = vi.spyOn(globalThis, "atob");
  await expect(read("bid:call", new AbortController().signal))
    .rejects.toThrow("Bid audio oversized");
  if (size === 65539) expect(decoder).not.toHaveBeenCalled();
});

it("checks cancellation before decoding an inline asset", async () => {
  const controller = new AbortController();
  controller.abort();
  const decoder = vi.spyOn(globalThis, "atob");
  await expect(readShowmatchAudio("bid:call", controller.signal))
    .rejects.toThrow("Bid audio cancelled");
  expect(decoder).not.toHaveBeenCalled();
});

it("checks cancellation after decoding an inline asset", async () => {
  const controller = new AbortController();
  const decode = atob;
  vi.spyOn(globalThis, "atob").mockImplementation((encoded) => {
    controller.abort();
    return decode(encoded);
  });
  await expect(readShowmatchAudio("bid:call", controller.signal))
    .rejects.toThrow("Bid audio cancelled");
});

it.each(["/media/audio/voice.wav", "bid:unknown", "toString", "__proto__"])(
  "delegates the non-build-bound key %s to readLocalAudio", async (path) => {
    const data = new ArrayBuffer(1);
    const reader = vi.spyOn(media, "readLocalAudio").mockResolvedValue(data);
    const signal = new AbortController().signal;
    expect(await readShowmatchAudio(path, signal)).toBe(data);
    expect(reader).toHaveBeenCalledExactlyOnceWith(path, signal);
  });

it.each([
  "/assets/bid-call.wav", "https://other.test/media/audio/a.wav",
  "data:audio/wav;base64,AAAA", "/media/audio/a.wav?token=secret",
])("keeps the local loader's rejection for %s", async (path) => {
  vi.stubGlobal("location", { origin: "http://localhost:5173" });
  await expect(readShowmatchAudio(path, new AbortController().signal))
    .rejects.toThrow("Local audio path rejected");
});
