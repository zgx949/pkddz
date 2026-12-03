/** Optional live-only monotonic clock; never changes the show playhead or protocol. */
import { useEffect, useRef, useState } from "react";
import type { HudFacts } from "../../table/overlay/hud-facts";
import { buildHudFacts } from "./hud-facts";
import type { ArenaPlaybackState } from "./playback";
import type { ArenaLive } from "../session/types";
export interface HudClock {
  now(): number;
  request(callback: () => void): number;
  cancel(handle: number): void;
}
const browserClock: HudClock = {
  now: () => performance.now(),
  request: (callback) => requestAnimationFrame(callback),
  cancel: (handle) => cancelAnimationFrame(handle),
};
interface Anchor {
  key: string; turn: string; at: number; remaining: number; max: number;
  running: boolean; timer: NonNullable<HudFacts["turnTimer"]>;
}
function budgetKey(live: ArenaLive): string {
  return JSON.stringify([live.game_id, live.state.turn_id, live.seq,
    Math.max(0, live.state.budget?.time_left_ms ?? 0)]);
}
function matchesVisibleTurn(view: ArenaPlaybackState, live: ArenaLive | null) {
  const overlay = view.state?.overlay;
  if (!overlay || !live || overlay.turn_id === null || overlay.seat === null) {
    return false;
  }
  if (overlay.status !== "PLAYING" && overlay.status !== "SUSPENDED") return false;
  if (overlay.status === "SUSPENDED" && live.status === "running") return false;
  return overlay.turn_id === live.state.turn_id && overlay.seat === live.thinking_seat;
}
function remaining(anchor: Anchor, now: number): number {
  let elapsed = 0;
  if (anchor.running) elapsed = Math.max(0, now - anchor.at);
  return Math.max(0, Math.min(anchor.timer.remainingMs, anchor.remaining - elapsed));
}
function nextAnchor(previous: Anchor | null, live: ArenaLive, running: boolean,
  now: number): Anchor {
  const budget = Math.max(0, live.state.budget?.time_left_ms ?? 0);
  const turn = JSON.stringify([live.game_id, live.state.turn_id, live.thinking_seat]);
  const key = budgetKey(live);
  let amount = budget;
  let maximum = budget;
  if (previous?.turn === turn) {
    maximum = Math.max(previous.max, budget);
    if (previous.key === key) amount = remaining(previous, now);
  }
  return { key, turn, at: now, remaining: amount, max: maximum, running,
    timer: { seat: live.thinking_seat!, remainingMs: amount,
      maxMs: maximum, frozen: !running } };
}
export interface HudOptions { clock?: HudClock; connected?: boolean }
export function useHud(view: ArenaPlaybackState, live: ArenaLive | null,
  options: HudOptions = {}): HudFacts {
  const clock = options.clock ?? browserClock;
  const anchor = useRef<Anchor | null>(null);
  const [timer, setTimer] = useState<HudFacts["turnTimer"]>(null);
  const liveMode = view.mode === "live";
  const available = !!live && live.thinking_seat !== null
    && live.state.turn_id !== null && !!live.state.budget
    && Number.isFinite(live.state.budget.time_left_ms)
    && view.timeline?.game_id === live.game_id
    && live.state.game_id === live.game_id;
  const visible = liveMode && available;
  const running = visible && live?.status === "running" && view.playing
    && options.connected !== false && !live.error;
  useEffect(() => {
    if (!available || !live) {
      anchor.current = null;
      setTimer(null);
      return;
    }
    anchor.current = nextAnchor(anchor.current, live, running, clock.now());
    setTimer(anchor.current.timer);
    return scheduleClock(anchor, clock, setTimer);
  }, [clock, available, running, live?.game_id, live?.state.turn_id,
    live?.thinking_seat, live?.seq, live?.state.budget?.time_left_ms]);
  let turnTimer = timer;
  // Live cues may trail facts; keep the budget anchor, but never label an old turn.
  if (!visible || !matchesVisibleTurn(view, live)
    || !live || anchor.current?.key !== budgetKey(live)) turnTimer = null;
  return { ...buildHudFacts(view, live), turnTimer };
}
function scheduleClock(anchor: { current: Anchor | null }, clock: HudClock,
  update: (timer: HudFacts["turnTimer"]) => void): (() => void) | undefined {
  if (!anchor.current?.running) return;
  let handle = 0;
  function frame() {
    const current = anchor.current;
    if (!current?.running) return;
    current.timer = { ...current.timer, remainingMs: remaining(current, clock.now()) };
    update(current.timer);
    if (current.timer.remainingMs > 0) handle = clock.request(frame);
  }
  handle = clock.request(frame);
  return () => clock.cancel(handle);
}
