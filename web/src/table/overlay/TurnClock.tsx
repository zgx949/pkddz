/** A controlled clock: no effect, scheduling, wall time, or guessed deadline. */
import type { HudFacts } from "./hud-facts";
export function TurnClock({ timer }: { timer?: HudFacts["turnTimer"] }) {
  let seconds = "--";
  let progress = 0;
  let urgent = false;
  let frozen = false;
  if (timer && Number.isFinite(timer.remainingMs) && Number.isFinite(timer.maxMs)) {
    const remaining = Math.max(0, timer.remainingMs);
    seconds = String(Math.ceil(remaining / 1000));
    if (timer.maxMs > 0) progress = Math.min(1, remaining / timer.maxMs);
    urgent = remaining <= 10000;
    frozen = timer.frozen;
  }
  let label = `行动剩余 ${seconds} 秒`;
  if (frozen) label += " · 已冻结";
  return <div className="hud-clock" data-urgent={urgent} data-frozen={frozen}
    role="img" aria-label={label}>
    <svg viewBox="0 0 100 110" aria-hidden="true">
      <path d="M19 15L9 27M81 15L91 27M30 96L25 104M70 96L75 104"
        fill="none" stroke="currentColor" strokeWidth="7" strokeLinecap="round" />
      <circle className="hud-clock-track" cx="50" cy="55" r="35" />
      <circle cx="50" cy="55" r="35" pathLength="100"
        strokeDasharray={`${progress * 100} 100`} transform="rotate(-90 50 55)" />
    </svg><strong>{seconds}</strong>
  </div>;
}
