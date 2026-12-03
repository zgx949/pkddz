/** Independent API; no production page mounts audio in this delivery. */
export { createStageAudio } from "./controller";
export { StageAudioControl } from "./StageAudioControl";
export { useStageAudio } from "./useStageAudio";
export type { AudioControl } from "./useStageAudio";
export type {
  AudioFrame, AudioOptions, AudioRuntime, AudioSnapshot, CueName, StageAudio,
  DecodedAudio, SoundHandle, VoiceRequest,
} from "./types";
