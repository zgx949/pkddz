/** Director samples calibrate one instance's monotonic presentation clock. */
import type { PlayheadMessage } from "../../shared/types";

export interface StageClock {
  now(): number;
  epoch(): number;
  request(callback: () => void): number;
  cancel(handle: number): void;
}
export const browserClock: StageClock = {
  now: () => performance.now(), epoch: () => Date.now(),
  request: (callback) => requestAnimationFrame(callback),
  cancel: (handle) => cancelAnimationFrame(handle),
};

export class PresentationClock {
  private anchor = 0;
  private at = 0;
  private rate = 1;
  private playing = false;
  private calibrated = false;
  constructor(private clock: StageClock, private render: boolean) {}
  time(): number {
    if (this.render || !this.playing) return this.anchor;
    return this.anchor + Math.max(0, this.clock.now() - this.at) * this.rate;
  }
  calibrate(message: PlayheadMessage): void {
    let target = message.t_ms;
    if (!this.render && message.playing) {
      target += Math.max(0, this.clock.epoch() - message.sent_at) * message.rate;
    }
    const current = this.time();
    let next = current;
    if (!this.calibrated || this.render || !message.playing
      || this.playing !== message.playing || this.rate !== message.rate
      || Math.abs(target - current) > 100) next = target;
    this.anchor = next;
    if (!this.render) this.at = this.clock.now();
    this.rate = message.rate; this.playing = message.playing;
    this.calibrated = true;
  }
  seek(time: number): void {
    if (!Number.isFinite(time)) throw new RangeError("Seek time must be finite");
    this.anchor = Math.max(0, time);
    if (!this.render) this.at = this.clock.now();
  }
  freeze(): void { this.seek(this.time()); this.playing = false; }
  reset(): void {
    this.anchor = 0; this.playing = false; this.calibrated = false;
  }
}
