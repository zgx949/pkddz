/** P2-2: decoded body bytes, cancellation and reader ownership bound every download. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { readLocalAudio } from "../../src/audio/transport/media";
import { settle } from "./test-support";

const LIMIT = 8 * 1024 * 1024;
const CHUNK = 65536;
const PATH = "/media/audio/stream.wav";

afterEach(() => { vi.unstubAllGlobals(); });

function response(body: ReadableStream<Uint8Array>, headers = {}) {
  const value = new Response(body, {
    headers: { "content-type": "audio/wav", ...headers },
  });
  vi.stubGlobal("fetch", vi.fn(async () => value));
  const reader = vi.spyOn(body, "getReader");
  const arrayBuffer = vi.spyOn(value, "arrayBuffer");
  return { value, reader, arrayBuffer };
}

function chunked(sizes: readonly number[]) {
  let reads = 0;
  const cancel = vi.fn();
  const body = new ReadableStream<Uint8Array>({
    pull(controller) {
      const size = sizes[reads++];
      if (size === undefined) { controller.close(); return; }
      controller.enqueue(new Uint8Array(size).fill(reads));
    }, cancel,
  }, { highWaterMark: 0 });
  return { body, cancel, reads: () => reads };
}

describe("bounded local streaming", () => {
  it("joins small chunks and releases the reader without arrayBuffer", async () => {
    const stream = chunked([2, 3]); const h = response(stream.body);
    const result = await readLocalAudio(PATH, new AbortController().signal);
    expect([...new Uint8Array(result)]).toEqual([1, 1, 2, 2, 2]);
    expect(h.arrayBuffer).not.toHaveBeenCalled();
    expect(stream.body.locked).toBe(false);
    expect(stream.cancel).not.toHaveBeenCalled();
  });

  it("accepts exactly 8 MiB, including when no length header is present", async () => {
    const stream = chunked([LIMIT / 2, LIMIT / 2]); response(stream.body);
    const result = await readLocalAudio(PATH, new AbortController().signal);
    expect(result.byteLength).toBe(LIMIT);
    expect(stream.body.locked).toBe(false);
    expect(stream.cancel).not.toHaveBeenCalled();
  });

  it("cancels the first chunk over 8 MiB before EOF", async () => {
    const stream = chunked(Array.from({ length: 192 }, () => CHUNK));
    const h = response(stream.body);
    await expect(readLocalAudio(PATH, new AbortController().signal)).rejects.toThrow();
    expect(stream.reads()).toBe(129); expect(stream.cancel).toHaveBeenCalledTimes(1);
    expect(stream.body.locked).toBe(false);
    expect(h.arrayBuffer).not.toHaveBeenCalled();
  });

  it("checks bytes when the length header understates them", async () => {
    const stream = chunked([LIMIT, 1, CHUNK]);
    response(stream.body, { "content-length": "2" });
    await expect(readLocalAudio(PATH, new AbortController().signal)).rejects.toThrow();
    expect(stream.reads()).toBe(2); expect(stream.cancel).toHaveBeenCalledTimes(1);
    expect(stream.body.locked).toBe(false);
  });

  it("cancels an oversized header before acquiring a reader", async () => {
    const stream = chunked([CHUNK]);
    const h = response(stream.body, { "content-length": String(LIMIT + 1) });
    await expect(readLocalAudio(PATH, new AbortController().signal)).rejects.toThrow();
    expect(h.reader).not.toHaveBeenCalled(); expect(stream.reads()).toBe(0);
    expect(stream.cancel).toHaveBeenCalledTimes(1);
    expect(stream.body.locked).toBe(false);
  });

  it("Abort cancels a pending read and releases ownership", async () => {
    const cancel = vi.fn(); const body = new ReadableStream<Uint8Array>({ cancel });
    response(body); const abort = new AbortController();
    const remove = vi.spyOn(abort.signal, "removeEventListener");
    const result = readLocalAudio(PATH, abort.signal); await settle(); abort.abort();
    await expect(result).rejects.toThrow();
    expect(cancel).toHaveBeenCalledTimes(1); expect(body.locked).toBe(false);
    expect(remove).toHaveBeenCalledWith("abort", expect.any(Function));
  });

  it("rejects missing body with no unbounded fallback", async () => {
    const value = new Response(null, { headers: { "content-type": "audio/wav" } });
    vi.stubGlobal("fetch", vi.fn(async () => value));
    const arrayBuffer = vi.spyOn(value, "arrayBuffer");
    await expect(readLocalAudio(PATH, new AbortController().signal)).rejects.toThrow();
    expect(arrayBuffer).not.toHaveBeenCalled();
  });

  it("releases an errored reader and redacts its exception", async () => {
    const body = new ReadableStream<Uint8Array>({
      pull(controller) { controller.error(new Error("private://secret-url")); },
    }); response(body);
    await expect(readLocalAudio(PATH, new AbortController().signal))
      .rejects.toThrow("Local audio cancelled or unavailable");
    expect(body.locked).toBe(false);
  });

  it("an already aborted request never starts network IO", async () => {
    const fetcher = vi.fn(); vi.stubGlobal("fetch", fetcher);
    const abort = new AbortController(); abort.abort();
    await expect(readLocalAudio(PATH, abort.signal)).rejects.toThrow();
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("releases the reader even if cancellation itself rejects", async () => {
    const body = new ReadableStream<Uint8Array>({
      pull(controller) { controller.enqueue(new Uint8Array(LIMIT + 1)); },
      cancel() { return Promise.reject(new Error("private cancellation detail")); },
    }, { highWaterMark: 0 }); response(body);
    await expect(readLocalAudio(PATH, new AbortController().signal))
      .rejects.toThrow("Local audio cancelled or unavailable");
    expect(body.locked).toBe(false);
  });

  it("stops on the first small chunk crossing the bound", async () => {
    const size = 1024;
    const stream = chunked(Array.from({ length: LIMIT / size + 20 }, () => size));
    response(stream.body);
    await expect(readLocalAudio(PATH, new AbortController().signal)).rejects.toThrow();
    expect(stream.reads()).toBe(LIMIT / size + 1);
    expect(stream.cancel).toHaveBeenCalledTimes(1);
    expect(stream.body.locked).toBe(false);
  });
});
