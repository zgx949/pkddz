/** Build-bound MP3 fetches reject wrong MIME, redirect, oversize and abort. */
import { afterEach, expect, it, vi } from "vitest";
import { readMusic, MUSIC_ASSETS } from "../../../src/audio/bgm/media";

afterEach(() => vi.unstubAllGlobals());
it("reads only the exact bundled track and omits credentials", async () => {
  const bytes = new Uint8Array([73, 68, 51, 4]);
  const fetcher = vi.fn(async () => new Response(bytes, {
    headers: { "content-type": "audio/mpeg" },
  }));
  vi.stubGlobal("fetch", fetcher);
  const abort = new AbortController();
  expect(new Uint8Array(await readMusic("lobby", abort.signal))).toEqual(bytes);
  expect(fetcher).toHaveBeenCalledWith(new URL(MUSIC_ASSETS.lobby,
    location.origin).href, expect.objectContaining({ signal: abort.signal,
    credentials: "omit", redirect: "error", mode: "same-origin" }));
});
it.each([
  [404, "audio/mpeg", "4"], [200, "text/html", "4"],
  [200, "audio/mpeg", "3000000"],
])("rejects %s %s length=%s", async (status, mime, length) => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response("oops", {
    status: Number(status), headers: { "content-type": String(mime),
      "content-length": String(length) },
  })));
  await expect(readMusic("game", new AbortController().signal)).rejects.toThrow();
});
it("bounds actual streamed bytes and cancels once the cap is crossed", async () => {
  const cancel = vi.fn();
  const stream = new ReadableStream<Uint8Array>({
    start(controller) { controller.enqueue(new Uint8Array(2 * 1024 * 1024 + 1)); },
    cancel,
  });
  vi.stubGlobal("fetch", vi.fn(async () => new Response(stream, {
    headers: { "content-type": "audio/mpeg" },
  })));
  await expect(readMusic("lobby", new AbortController().signal))
    .rejects.toThrow("oversized");
  expect(cancel).toHaveBeenCalledOnce(); expect(stream.locked).toBe(false);
});
it("performs no request for an already cancelled music load", async () => {
  const fetcher = vi.fn(); vi.stubGlobal("fetch", fetcher);
  const abort = new AbortController(); abort.abort();
  await expect(readMusic("game", abort.signal)).rejects.toThrow("rejected");
  expect(fetcher).not.toHaveBeenCalled();
});
