/** Resource policy is proven before network IO, including URL normalization traps. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { localAudioPath, readLocalAudio } from "../../src/audio/transport/media";

afterEach(() => { vi.unstubAllGlobals(); });

describe("strict local audio paths", () => {
  it.each([
    "//localhost:5173/media/audio/a.wav", "https://other.test/media/audio/a.wav",
    "data:audio/wav;base64,AAA", "blob:http://localhost:5173/id",
    "/media/audio/%2e%2e/a.wav", "/media/audio/%252e%252e/a.wav",
    "/media/audio/../audio/a.wav", "/media/./audio/a.wav",
    "/media/audio/a.wav?token=private", "/media/audio/a.wav#secret",
    "/media/audio/a.env.json", "/media/audio/a.svg", "/media/video/a.wav",
    "/media/audio/sub/a.wav", "/media/audio/a\\b.wav", " /media/audio/a.wav",
    "https://user:private@localhost:5173/media/audio/a.wav",
    "media/audio/a.wav", "ftp://localhost:5173/media/audio/a.wav",
  ])("rejects an unapproved resource %s", (value) => {
    expect(localAudioPath(value, "http://localhost:5173")).toBeNull();
  });

  it.each(["wav", "mp3", "ogg", "m4a"])("allows local %s", (extension) => {
    const path = `/media/audio/a_12-${extension}.${extension}`;
    expect(localAudioPath(path, "http://localhost:5173")).toBe(path);
    expect(localAudioPath(`http://localhost:5173${path}`,
      "http://localhost:5173")).toBe(path);
  });

  it("omits credentials and referrers, denies redirects and aborts", async () => {
    const fetcher = vi.fn(async () => new Response(new Uint8Array([1, 2]), {
      headers: { "content-type": "audio/wav; charset=binary" },
    }));
    vi.stubGlobal("fetch", fetcher);
    const abort = new AbortController();
    const bytes = await readLocalAudio("/media/audio/a.wav", abort.signal);
    expect(bytes.byteLength).toBe(2);
    expect(fetcher).toHaveBeenCalledWith("/media/audio/a.wav", expect.objectContaining({
      mode: "same-origin", credentials: "omit", redirect: "error",
      referrerPolicy: "no-referrer", signal: abort.signal,
    }));
    abort.abort();
    await expect(readLocalAudio("/media/audio/a.wav", abort.signal)).rejects.toThrow();
  });

  it.each([
    { type: "text/html", status: 200, length: "2" },
    { type: "audio/wav", status: 404, length: "2" },
    { type: "audio/wav", status: 200, length: "9000000" },
  ])("rejects a bad audio response %#", async ({ type, status, length }) => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("xx", {
      status, headers: { "content-type": type, "content-length": length },
    })));
    await expect(readLocalAudio("/media/audio/a.wav",
      new AbortController().signal)).rejects.toThrow();
  });
});
