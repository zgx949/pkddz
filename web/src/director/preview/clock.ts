/** One explicit director clock; tests inject monotonic and UTC sources. */
export interface ClockSource {
  now(): number;
  utc(): number;
  request(callback: () => void): number;
  cancel(handle: number): void;
}
export const browserClock: ClockSource = {
  now: () => performance.now(),
  utc: () => Date.now(),
  request: (callback) => requestAnimationFrame(callback),
  cancel: (handle) => cancelAnimationFrame(handle),
};
export class DirectorClock {
  private anchor = 0;
  private anchorTime = 0;
  private duration = 0;
  playing = false;
  rate = 1;
  constructor(readonly source: ClockSource) {}
  time(): number {
    let value = this.anchorTime;
    if (this.playing)
      value += Math.max(0, this.source.now() - this.anchor) * this.rate;
    return Math.min(this.duration, Math.max(0, value));
  }
  seek(time: number): void {
    if (!Number.isFinite(time)) throw new RangeError("Seek must be finite");
    this.anchorTime = Math.min(this.duration, Math.max(0, time));
    this.anchor = this.source.now();
    if (this.anchorTime === this.duration) this.playing = false;
  }
  bounds(duration: number): void {
    this.duration = duration;
    this.seek(this.time());
  }
  play(playing: boolean): void {
    const time = this.time();
    this.playing = playing && time < this.duration;
    this.seek(time);
  }
  speed(rate: number): void {
    if (!Number.isFinite(rate) || rate < 0.5 || rate > 8)
      throw new RangeError("Rate outside 0.5–8");
    this.seek(this.time());
    this.rate = rate;
  }
}
