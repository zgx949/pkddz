/** Coordinate opt-in sound with a fixed transport before exposing playable frames. */
import { useEffect, useLayoutEffect, useState } from "react";
import type { AudioFrame, AudioOptions } from "../../audio/types";
import { useStageAudio } from "../../audio/useStageAudio";
import { upcomingAudio } from "../../audio/transport/prefetch";
import type { ArenaPlayback, ArenaPlaybackState } from "./playback";

const EMPTY_IDENTITY = Object.freeze({ gameId: "", revision: 0 });

/** Polling object identity is irrelevant; the audio core compares game/revision. */
export function arenaAudioFrame(view: ArenaPlaybackState, ready: boolean): AudioFrame {
  let identity: AudioFrame["identity"] = EMPTY_IDENTITY;
  let state = null;
  let rate = view.rate;
  if (view.timeline)
    identity = { gameId: view.timeline.game_id, revision: view.timeline.rev };
  if (view.timeline) state = view.state;
  const synchronized = ready && view.presentationRate === view.rate;
  if (synchronized) rate = view.presentationRate;
  return {
    identity, state, rate, seekId: view.seekCommandId,
    prefetch: upcomingAudio(view.timeline?.clips ?? [], view.time),
    playing: synchronized && view.playing && !!view.timeline
      && view.time < view.timeline.duration_ms,
  };
}

/** Unlock sees a nonplaying frame; layout synchronization then releases audio. */
export function useArenaAudio(view: ArenaPlaybackState, playback: ArenaPlayback,
  audible: boolean, options: AudioOptions & { lobbyMusic?: boolean } = {}) {
  const [synchronized, setSynchronized] = useState(false);
  const frame = arenaAudioFrame(view, audible && synchronized);
  const audio = useStageAudio(options.lobbyMusic ? { ...frame, playing: false,
    music: { track: "lobby", playing: true, timeMs: 0, rate: 1, gameId: "lobby", seekId: "lobby" } } : frame, options);
  useLayoutEffect(() => {
    const enabled = audio.snapshot.mode === "enabled";
    playback.audioSync(enabled);
    setSynchronized(enabled);
  }, [audio.snapshot.mode, audio.snapshot.issue, audio.mute, playback]);
  useEffect(() => {
    const stop = () => {
      playback.audioSync(false);
      setSynchronized(false);
    };
    window.addEventListener("pagehide", stop);
    return () => {
      window.removeEventListener("pagehide", stop);
      playback.audioSync(false);
    };
  }, [playback]);
  return audio;
}
