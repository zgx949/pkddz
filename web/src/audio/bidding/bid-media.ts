/** Twelve build-bound voices; inline bytes never depend on static WAV routes. */
import call from "../../stage/audio/assets/bid-seat0-call.wav?inline";
import noCall from "../../stage/audio/assets/bid-seat0-no_call.wav?inline";
import rob from "../../stage/audio/assets/bid-seat0-rob.wav?inline";
import noRob from "../../stage/audio/assets/bid-seat0-no_rob.wav?inline";
import call1 from "../../stage/audio/assets/bid-seat1-call.wav?inline";
import noCall1 from "../../stage/audio/assets/bid-seat1-no_call.wav?inline";
import rob1 from "../../stage/audio/assets/bid-seat1-rob.wav?inline";
import noRob1 from "../../stage/audio/assets/bid-seat1-no_rob.wav?inline";
import call2 from "../../stage/audio/assets/bid-seat2-call.wav?inline";
import noCall2 from "../../stage/audio/assets/bid-seat2-no_call.wav?inline";
import rob2 from "../../stage/audio/assets/bid-seat2-rob.wav?inline";
import noRob2 from "../../stage/audio/assets/bid-seat2-no_rob.wav?inline";
import { readLocalAudio } from "../transport/media";
const ASSETS: Readonly<Record<string, string>> = Object.freeze({
  "bid:call": call, "bid:no_call": noCall, "bid:rob": rob, "bid:no_rob": noRob,
  "bid:0:call": call, "bid:0:no_call": noCall,
  "bid:0:rob": rob, "bid:0:no_rob": noRob,
  "bid:1:call": call1, "bid:1:no_call": noCall1,
  "bid:1:rob": rob1, "bid:1:no_rob": noRob1,
  "bid:2:call": call2, "bid:2:no_call": noCall2,
  "bid:2:rob": rob2, "bid:2:no_rob": noRob2,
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
  let rate = 0;
  while (offset + 8 <= bytes.byteLength) {
    const size = view.getUint32(offset + 4, true);
    if (offset + 8 + size > bytes.byteLength) return false;
    if (word(offset) === "fmt ") {
      if (size < 16) return false;
      rate = view.getUint32(offset + 12, true);
      format = view.getUint16(offset + 8, true) === 1
        && view.getUint16(offset + 10, true) === 1
        && [16000, 24000].includes(rate)
        && view.getUint32(offset + 16, true) === rate * 2
        && view.getUint16(offset + 20, true) === 2
        && view.getUint16(offset + 22, true) === 16;
    }
    if (word(offset) === "data") data += size;
    offset += 8 + size + size % 2;
  }
  return format && offset === bytes.byteLength && data > 0
    && data % 2 === 0 && data / (rate * 2) <= 1.2;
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
