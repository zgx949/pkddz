/** Strict same-origin local audio allowlist, checked before any resource IO. */
const LOCAL_AUDIO = /^\/media\/audio\/[A-Za-z0-9_-]{1,128}\.(wav|mp3|ogg|m4a)$/;
const TYPES = new Set([
  "audio/wav", "audio/x-wav", "audio/wave", "audio/vnd.wave",
  "audio/mpeg", "audio/ogg", "audio/mp4",
]);
const MAX_BYTES = 8 * 1024 * 1024;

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
  if (localAudioPath(path, location.origin) !== path) {
    throw new Error("Local audio path rejected");
  }
  const response = await fetch(path, {
    signal, mode: "same-origin", credentials: "omit", redirect: "error",
    referrerPolicy: "no-referrer",
  });
  const mime = response.headers.get("content-type")?.split(";")[0]?.toLowerCase();
  const length = Number(response.headers.get("content-length"));
  if (!response.ok || !TYPES.has(mime ?? "") || length > MAX_BYTES) {
    throw new Error("Local audio unavailable");
  }
  const bytes = await response.arrayBuffer();
  if (signal.aborted || bytes.byteLength > MAX_BYTES) {
    throw new Error("Local audio cancelled or oversized");
  }
  return bytes;
}
