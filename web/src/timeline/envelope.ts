/** Pure 20ms envelope sampling; URL loading belongs to the media boundary. */
import { TimelineEvaluationError } from "./validation";

export const ENVELOPE_SAMPLE_MS = 20;

/** Explicitly loaded samples, keyed by the existing audio.payload.envelope URL. */
export type LoadedEnvelopes = Readonly<Record<string, readonly number[]>>;

/** Missing/empty/exhausted envelopes are silent; malformed samples fail loudly. */
export function sampleEnvelope(
  samples: readonly number[] | undefined, offsetMs: number,
): number {
  if (!Number.isFinite(offsetMs) || offsetMs < 0) {
    throw new TimelineEvaluationError("Envelope offset must be finite and nonnegative");
  }
  if (samples === undefined) return 0;
  samples.forEach((sample) => {
    if (!Number.isFinite(sample) || sample < 0 || sample > 1) {
      throw new TimelineEvaluationError(
        "Envelope samples must be finite weights in [0,1]",
      );
    }
  });
  return samples[Math.floor(offsetMs / ENVELOPE_SAMPLE_MS)] ?? 0;
}
