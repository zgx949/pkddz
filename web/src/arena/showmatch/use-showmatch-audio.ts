/** Homepage-only silent lifecycle, including pagehide/pageshow and StrictMode. */
import { useCallback, useEffect, useRef, useState } from "react";
import { createShowmatchAudio,
  type ShowmatchAudio } from "../../stage/audio/showmatch-audio";
import type { ShowmatchAudioFrame } from "../../stage/audio/bid-audio";
import { MUTED_AUDIO, type AudioOptions,
  type AudioSnapshot } from "../../stage/audio/types";
import type { ShowmatchPlaybackState } from "./playback";
import { useMusicControl } from "../../stage/audio/bgm/useMusicControl";

export { showmatchAudioAllowed } from "./audio-policy";

export function showmatchAudioFrame(view: ShowmatchPlaybackState,
  audible: boolean): ShowmatchAudioFrame {
  // A live prefix ending is an armed transport waiting for facts, not a pause.
  const continuing = view.mode !== "replay"
    || view.time < (view.timeline?.duration_ms ?? 0);
  return { state: view.state, playing: audible && view.playing
    && view.timeline !== null && continuing,
  rate: view.rate, seekId: view.seekCommandId };
}
export function useShowmatchAudio(view: ShowmatchPlaybackState, audible: boolean,
  options: AudioOptions & { voiceProfiles?: readonly string[]; lobbyMusic?: boolean } = {}) {
  const owner = useRef<ShowmatchAudio | null>(null);
  const music = useMusicControl(owner);
  const frame: ShowmatchAudioFrame = { ...showmatchAudioFrame(view, audible && !options.lobbyMusic), voiceProfiles: options.voiceProfiles,
    ...(options.lobbyMusic ? { music: { track: "lobby", playing: true, timeMs: 0, rate: 1, gameId: "lobby", seekId: "lobby" } as const } : {}) };
  const latest = useRef(frame); latest.current = frame;
  const initial = useRef(options);
  const [snapshot, setSnapshot] = useState<AudioSnapshot>(MUTED_AUDIO);
  useEffect(() => {
    let unsubscribe = () => {};
    const start = () => {
      if (owner.current) return;
      const audio = createShowmatchAudio(initial.current);
      owner.current = audio;
      unsubscribe = audio.subscribe(() => {
        setSnapshot(audio.getSnapshot()); music.refresh();
      });
      audio.update(latest.current); setSnapshot(audio.getSnapshot());
      music.refresh();
    };
    const stop = () => {
      unsubscribe(); owner.current?.dispose(); owner.current = null;
      setSnapshot(MUTED_AUDIO);
    };
    start();
    window.addEventListener("pagehide", stop);
    window.addEventListener("pageshow", start);
    return () => {
      window.removeEventListener("pagehide", stop);
      window.removeEventListener("pageshow", start); stop();
    };
  }, []);
  useEffect(() => { owner.current?.update(frame); }, [frame]);
  const enable = useCallback(async (event: Pick<Event, "isTrusted" | "type">) => {
    await owner.current?.enable(event);
  }, []);
  const mute = useCallback(() => owner.current?.mute(), []);
  return { snapshot, enable, mute, music: music.control };
}
