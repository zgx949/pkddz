/** Bid transport adapter shares the original StageAudio runtime owner. */
import type { ShowmatchState } from "../../timeline/showmatch-state";
import { bidCues } from "./bid-cues";
import { BidVoices } from "./bid-voices";
import type { AudioRuntime } from "../types";
export interface ShowmatchAudioFrame {
  music?: import("../bgm/types").MusicFrame;
  state: ShowmatchState | null;
  playing: boolean;
  rate: number;
  seekId: number;
  voiceProfiles?: readonly string[];
}
export class BidAudio {
  private frame: ShowmatchAudioFrame | null = null;
  private voices: BidVoices | null = null;
  private observed = 0;
  constructor(private now = () => performance.now(), private volume = .9) {}
  attach(runtime: AudioRuntime, fail: () => void): void {
    this.dispose();
    this.voices = new BidVoices(runtime, () => this.position(), fail, this.volume);
    this.voices.prepare();
  }
  private position() {
    let time = this.frame?.state?.timeMs ?? 0;
    const rate = this.frame?.rate ?? 1;
    if (this.frame?.playing) time += Math.max(0, this.now() - this.observed) * rate;
    return { time, rate, playing: this.frame?.playing === true };
  }
  update(frame: ShowmatchAudioFrame, enabled: boolean): void {
    const previous = this.frame;
    const reset = !previous || previous.seekId !== frame.seekId
      || previous.rate !== frame.rate || previous.playing !== frame.playing
      || previous.state?.timeline.game_id !== frame.state?.timeline.game_id
      || (frame.state?.timeMs ?? 0) < (previous.state?.timeMs ?? 0);
    if (reset || !enabled || !frame.playing) this.voices?.clear();
    this.frame = frame; this.observed = this.now();
    if (!reset && enabled && frame.playing)
      bidCues(previous.state, frame.state).forEach((cue) => this.voices?.play(cue, frame.voiceProfiles));
  }
  dispose(): void { this.voices?.dispose(); this.voices = null; this.frame = null; }
}
