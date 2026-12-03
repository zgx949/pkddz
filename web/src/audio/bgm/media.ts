/** Exactly two build-bound, user-supplied MP3s; no remote music lookup. */
import lobby from "../../stage/audio/assets/bgm-lobby.mp3?url";
import game from "../../stage/audio/assets/bgm-game.mp3?url";
import type { MusicTrack } from "./types";

export const MUSIC_ASSETS = Object.freeze({ lobby, game });
const MAX_BYTES = 2 * 1024 * 1024;

async function readBytes(response: Response, signal: AbortSignal) {
  if (!response.body) throw new Error("Music body unavailable");
  const reader = response.body.getReader();
  const chunks: Uint8Array[] = [];
  let size = 0;
  const cancel = () => { void reader.cancel().catch(() => {}); };
  signal.addEventListener("abort", cancel, { once: true });
  try {
    while (true) {
      const item = await reader.read();
      if (signal.aborted) throw new Error("Music cancelled");
      if (item.done) break;
      size += item.value.byteLength;
      if (size > MAX_BYTES) throw new Error("Music oversized");
      chunks.push(item.value);
    }
  } finally {
    await Promise.allSettled([reader.cancel()]); reader.releaseLock();
    signal.removeEventListener("abort", cancel);
  }
  const output = new Uint8Array(size);
  let offset = 0;
  chunks.forEach((chunk) => { output.set(chunk, offset); offset += chunk.byteLength; });
  return output.buffer;
}

/** MIME, size, origin and redirect failures affect music alone. */
export async function readMusic(track: MusicTrack, signal: AbortSignal) {
  const url = new URL(MUSIC_ASSETS[track], location.origin);
  if (url.origin !== location.origin || url.search || url.hash || signal.aborted)
    throw new Error("Music binding rejected");
  const response = await fetch(url.href, { signal, mode: "same-origin",
    credentials: "omit", redirect: "error", referrerPolicy: "no-referrer" });
  const mime = response.headers.get("content-type")?.split(";")[0]?.toLowerCase();
  const size = Number(response.headers.get("content-length"));
  if (!response.ok || response.redirected || mime !== "audio/mpeg"
    || size > MAX_BYTES) {
    if (response.body) await Promise.allSettled([response.body.cancel()]);
    throw new Error("Music response rejected");
  }
  return readBytes(response, signal);
}
