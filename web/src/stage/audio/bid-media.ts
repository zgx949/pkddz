/** Only four build-bound local WAVs may enter the additional byte loader. */
import call from "./assets/bid-call.wav?inline";
import noCall from "./assets/bid-no-call.wav?inline";
import rob from "./assets/bid-rob.wav?inline";
import noRob from "./assets/bid-no-rob.wav?inline";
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
function inlineBytes(binding: string): ArrayBuffer {
  const prefix = /^data:audio\/(?:wav|x-wav|wave);base64,/.exec(binding);
  if (!prefix) throw new Error("Bid asset binding rejected");
  const encoded = binding.slice(prefix[0].length);
  if (encoded.length > Math.ceil(MAX_BYTES / 3) * 4)
    throw new Error("Bid audio oversized");
  const binary = atob(encoded);
  if (binary.length > MAX_BYTES) throw new Error("Bid audio oversized");
  return Uint8Array.from(binary, (character) => character.charCodeAt(0)).buffer;
}
export async function readShowmatchAudio(path: string,
  signal: AbortSignal): Promise<ArrayBuffer> {
  if (!Object.hasOwn(ASSETS, path)) return readLocalAudio(path, signal);
  if (signal.aborted) throw new Error("Bid audio cancelled");
  const bytes = inlineBytes(ASSETS[path]!);
  if (signal.aborted) throw new Error("Bid audio cancelled");
  if (!validBidWave(bytes)) throw new Error("Bid WAV rejected");
  return bytes;
}
