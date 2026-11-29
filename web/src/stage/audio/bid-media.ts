/** Only four build-bound local WAVs may enter the additional byte loader. */
import call from "./assets/bid-call.wav?url";
import noCall from "./assets/bid-no-call.wav?url";
import rob from "./assets/bid-rob.wav?url";
import noRob from "./assets/bid-no-rob.wav?url";
import { readLocalAudio } from "./media";
const ASSETS: Readonly<Record<string, string>> = Object.freeze({
  "bid:call": call, "bid:no_call": noCall, "bid:rob": rob, "bid:no_rob": noRob,
});
const MAX_BYTES = 65536;
export function validBidWave(bytes: ArrayBuffer): boolean {
  if (bytes.byteLength < 44 || bytes.byteLength > MAX_BYTES) return false;
  const view = new DataView(bytes);
  const word = (offset: number) => String.fromCharCode(...new Uint8Array(bytes,
    offset, 4));
  if (word(0) !== "RIFF" || word(8) !== "WAVE"
    || view.getUint32(4, true) + 8 !== bytes.byteLength) return false;
  let offset = 12;
  let format = false;
  let data = 0;
  while (offset + 8 <= bytes.byteLength) {
    const size = view.getUint32(offset + 4, true);
    if (offset + 8 + size > bytes.byteLength) return false;
    if (word(offset) === "fmt ") {
      if (size < 16) return false;
      format = view.getUint16(offset + 8, true) === 1
        && view.getUint16(offset + 10, true) === 1
        && view.getUint32(offset + 12, true) === 24000
        && view.getUint32(offset + 16, true) === 48000
        && view.getUint16(offset + 20, true) === 2
        && view.getUint16(offset + 22, true) === 16;
    }
    if (word(offset) === "data") data += size;
    offset += 8 + size + size % 2;
  }
  return format && offset === bytes.byteLength && data > 0
    && data % 2 === 0 && data / 48000 <= .58;
}
async function boundedBytes(response: Response, signal: AbortSignal) {
  if (!response.ok || response.redirected || !response.body)
    throw new Error("Bid audio unavailable");
  const reader = response.body.getReader();
  const chunks: Uint8Array[] = [];
  let size = 0;
  const cancel = () => { void reader.cancel(); };
  signal.addEventListener("abort", cancel, { once: true });
  try {
    while (true) {
      const item = await reader.read();
      if (signal.aborted) throw new Error("Bid audio cancelled");
      if (item.done) break;
      size += item.value.byteLength;
      if (size > MAX_BYTES) throw new Error("Bid audio oversized");
      chunks.push(item.value);
    }
  } finally {
    await reader.cancel(); reader.releaseLock();
    signal.removeEventListener("abort", cancel);
  }
  const output = new Uint8Array(size);
  let offset = 0;
  chunks.forEach((chunk) => { output.set(chunk, offset); offset += chunk.byteLength; });
  return output.buffer;
}
export async function readShowmatchAudio(path: string,
  signal: AbortSignal): Promise<ArrayBuffer> {
  if (!Object.hasOwn(ASSETS, path)) return readLocalAudio(path, signal);
  if (signal.aborted) throw new Error("Bid audio cancelled");
  const url = new URL(ASSETS[path]!, location.origin);
  if (url.origin !== location.origin || url.search || url.hash || url.username)
    throw new Error("Bid asset binding rejected");
  const response = await fetch(url.pathname, { signal, mode: "same-origin",
    credentials: "omit", redirect: "error", referrerPolicy: "no-referrer" });
  const bytes = await boundedBytes(response, signal);
  if (!validBidWave(bytes)) throw new Error("Bid WAV rejected");
  return bytes;
}
