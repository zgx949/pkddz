/** Strict same-origin local audio allowlist, checked before any resource IO. */
const LOCAL_AUDIO = /^\/media\/audio\/[A-Za-z0-9_-]{1,128}\.(wav|mp3|ogg|m4a)$/;
const TYPES = new Set([
  "audio/wav", "audio/x-wav", "audio/wave", "audio/vnd.wave",
  "audio/mpeg", "audio/ogg", "audio/mp4",
]);
const MAX_BYTES = 8 * 1024 * 1024;

function joinChunks(chunks: readonly Uint8Array[], size: number): ArrayBuffer {
  const output = new Uint8Array(size);
  let offset = 0;
  chunks.forEach((chunk) => { output.set(chunk, offset); offset += chunk.byteLength; });
  return output.buffer;
}

async function collectChunks(
  reader: ReadableStreamDefaultReader<Uint8Array>, signal: AbortSignal,
): Promise<ArrayBuffer> {
  const chunks: Uint8Array[] = [];
  let size = 0;
  while (true) {
    if (signal.aborted) throw new Error("Local audio cancelled");
    const { done, value } = await reader.read();
    if (signal.aborted) throw new Error("Local audio cancelled");
    if (done) return joinChunks(chunks, size);
    // Fetch bytes may come from another realm (Node Response in jsdom included).
    if (!ArrayBuffer.isView(value)
      || Object.prototype.toString.call(value) !== "[object Uint8Array]") {
      throw new Error("Invalid local audio bytes");
    }
    size += value.byteLength;
    if (size > MAX_BYTES) throw new Error("Local audio oversized");
    chunks.push(value);
  }
}

async function readBody(response: Response, signal: AbortSignal): Promise<ArrayBuffer> {
  if (!response.body) throw new Error("Local audio body unavailable");
  const reader = response.body.getReader();
  let cancellation: Promise<void> | null = null;
  const cancel = () => {
    cancellation ??= reader.cancel();
    return cancellation;
  };
  const abort = () => { void Promise.allSettled([cancel()]); };
  signal.addEventListener("abort", abort, { once: true });
  try {
    return await collectChunks(reader, signal);
  } catch {
    await Promise.allSettled([cancel()]);
    throw new Error("Local audio cancelled or unavailable");
  } finally {
    signal.removeEventListener("abort", abort);
    reader.releaseLock();
  }
}

/** Returns only a canonical path; rejects query/secret/encoded/traversal URLs. */
export function localAudioPath(value: string, origin: string): string | null {
  if (/[\s%\\?#]/.test(value) || value.startsWith("//")) return null;
  if (/(^|\/)\.{1,2}(\/|$)/.test(value)) return null;
  try {
    const base = new URL(origin);
    const url = new URL(value, base.origin);
    if (!/^https?:$/.test(url.protocol) || url.origin !== base.origin) return null;
    if (url.username || url.password || !LOCAL_AUDIO.test(url.pathname)) return null;
    if (!value.startsWith("/") && !value.startsWith(`${base.origin}/`)) return null;
    return url.pathname;
  } catch {
    return null;
  }
}

/** Downloads bounded local audio only; redirects and ambient credentials are denied. */
export async function readLocalAudio(
  path: string, signal: AbortSignal,
): Promise<ArrayBuffer> {
  if (localAudioPath(path, location.origin) !== path || signal.aborted) {
    throw new Error("Local audio path rejected");
  }
  const response = await fetch(path, {
    signal, mode: "same-origin", credentials: "omit", redirect: "error",
    referrerPolicy: "no-referrer",
  });
  const mime = response.headers.get("content-type")?.split(";")[0]?.toLowerCase();
  const length = Number(response.headers.get("content-length"));
  if (!response.ok || !TYPES.has(mime ?? "") || length > MAX_BYTES) {
    if (response.body) await Promise.allSettled([response.body.cancel()]);
    throw new Error("Local audio unavailable");
  }
  return readBody(response, signal);
}
