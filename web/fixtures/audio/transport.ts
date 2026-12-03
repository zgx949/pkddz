/** Fixture clock is local to this test page, outside pure stage evaluation. */
import { useEffect, useRef, useState } from "react";

export interface Transport {
  time: number;
  playing: boolean;
  rate: number;
  seekId: number;
  revision: number;
}

export function useTransport() {
  const [transport, setTransport] = useState<Transport>({
    time: 0, playing: false, rate: 1, seekId: 0, revision: 1,
  });
  const current = useRef(transport); current.current = transport;
  useEffect(() => {
    let before = performance.now();
    const timer = window.setInterval(() => {
      const now = performance.now(); const elapsed = now - before; before = now;
      setTransport((value) => {
        if (!value.playing) return value;
        return { ...value, time: Math.min(11999, value.time + elapsed * value.rate) };
      });
    }, 25);
    return () => { window.clearInterval(timer); };
  }, []);
  const set = (value: Partial<Transport>) => {
    setTransport((old) => ({ ...old, ...value }));
  };
  const seek = (time: number) => {
    setTransport((old) => ({ ...old, time, seekId: old.seekId + 1 }));
  };
  return { transport, current, set, seek };
}
