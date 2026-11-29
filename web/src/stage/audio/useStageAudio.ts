/** React lifecycle adapter; StrictMode remounts own fresh silent controllers. */
import { useCallback, useEffect, useRef, useState } from "react";
import { createStageAudio } from "./controller";
import {
  MUTED_AUDIO, type AudioFrame, type AudioOptions, type AudioSnapshot,
  type StageAudio,
} from "./types";

export interface AudioControl {
  readonly snapshot: AudioSnapshot;
  enable(event: Pick<Event, "isTrusted" | "type">): Promise<void>;
  mute(): void;
}

/** Options are mount-time configuration; pass explicit transport/seek frames. */
export function useStageAudio(
  frame: AudioFrame, options: AudioOptions = {},
): AudioControl {
  const controller = useRef<StageAudio | null>(null);
  const current = useRef(frame); current.current = frame;
  const initial = useRef(options);
  const [snapshot, setSnapshot] = useState<AudioSnapshot>(MUTED_AUDIO);
  useEffect(() => {
    let unsubscribe = () => {};
    const start = () => {
      if (controller.current) return;
      const audio = createStageAudio(initial.current);
      controller.current = audio;
      unsubscribe = audio.subscribe(() => { setSnapshot(audio.getSnapshot()); });
      audio.update(current.current); setSnapshot(audio.getSnapshot());
    };
    const stop = () => {
      unsubscribe(); controller.current?.dispose(); controller.current = null;
    };
    start();
    window.addEventListener("pagehide", stop);
    window.addEventListener("pageshow", start);
    return () => {
      window.removeEventListener("pagehide", stop);
      window.removeEventListener("pageshow", start); stop();
    };
  }, []);
  useEffect(() => { controller.current?.update(frame); }, [frame]);
  const enable = useCallback(async (event: Pick<Event, "isTrusted" | "type">) => {
    await controller.current?.enable(event);
  }, []);
  const mute = useCallback(() => { controller.current?.mute(); }, []);
  return { snapshot, enable, mute };
}
