/** Shared hook adapter for both existing audio owners; no extra context. */
import { useCallback, useState } from "react";
import { DEFAULT_MUSIC, type MusicControl } from "./types";
import type { MusicTransport } from "./transport";

export function useMusicControl(owner: { current: { music: MusicTransport } | null }) {
  const [snapshot, setSnapshot] = useState(DEFAULT_MUSIC);
  const refresh = useCallback(() => {
    setSnapshot(owner.current?.music.getSnapshot() ?? DEFAULT_MUSIC);
  }, [owner]);
  const setEnabled = useCallback((value: boolean) => {
    owner.current?.music.setEnabled(value);
  }, [owner]);
  const setVolume = useCallback((value: number) => {
    owner.current?.music.setVolume(value);
  }, [owner]);
  const control: MusicControl = { snapshot, setEnabled, setVolume };
  return { control, refresh };
}
