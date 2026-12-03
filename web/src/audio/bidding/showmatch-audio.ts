/** One existing StageAudio owns the sole context across bid/play boundaries. */
import { createStageAudio } from "../controller";
import { collectCues } from "../voices/cues";
import { createBrowserAudio } from "../transport/native";
import { readShowmatchAudio } from "./bid-media";
import { BidAudio, type ShowmatchAudioFrame } from "./bid-audio";
import { upcomingAudio } from "../transport/prefetch";
import { musicFrame } from "../bgm/frames";
import { AUDIO_FAILURE, audioVolume, type AudioFrame, type AudioOptions,
  type AudioRuntime,
  type SoundHandle, type StageAudio } from "../types";
export interface ShowmatchAudio extends Omit<StageAudio, "update"> {
  update(frame: ShowmatchAudioFrame): void;
}
function playFrame(frame: ShowmatchAudioFrame): AudioFrame {
  let state = null;
  if (frame.state?.kind === "play") state = frame.state.state;
  const play = frame.state?.timeline.segments.find((segment) => segment.kind === "play");
  const time = (frame.state?.timeMs ?? 0) - (play?.start_ms ?? 0);
  const value = { state, playing: frame.playing, rate: frame.rate,
    prefetch: upcomingAudio(play?.timeline.clips ?? [], time),
    identity: { gameId: frame.state?.timeline.game_id ?? "",
      revision: frame.state?.timeline.rev ?? 1 },
    seekId: `${frame.seekId}:${frame.state?.kind ?? "empty"}` };
  // Bid time belongs to the opening track; play time remains segment-local.
  return { ...value, music: frame.music ?? { ...musicFrame(value),
    timeMs: frame.state?.localTimeMs ?? 0,
    playing: frame.playing || frame.state === null } };
}
function reset(previous: ShowmatchAudioFrame | null, next: ShowmatchAudioFrame) {
  return !previous || previous.seekId !== next.seekId || previous.rate !== next.rate
    || previous.playing !== next.playing || previous.state?.kind !== next.state?.kind
    || previous.state?.timeline.game_id !== next.state?.timeline.game_id
    || (previous.state?.timeMs ?? 0) > (next.state?.timeMs ?? 0);
}
function endpointCues(previous: ShowmatchAudioFrame, next: ShowmatchAudioFrame,
  options: AudioOptions) {
  const before = previous.state;
  const after = next.state;
  if (before?.kind !== "play" || after?.kind !== "play"
    || before.localTimeMs !== after.localTimeMs) return [];
  const prior = before.timeline.segments[1];
  if (prior?.kind !== "play") return [];
  // Appended facts can start at an already observed endpoint. An earlier probe
  // feeds the strict crossing collector; only previously absent source IDs pass.
  // Neither the canonical timeline nor the submitted/rendered frame is changed.
  const probe = { ...playFrame(previous),
    state: { ...before.state, timeMs: before.localTimeMs - 1 } };
  return collectCues(probe, playFrame(next), options).filter((cue) =>
    !prior.timeline.clips.some((clip) => clip.id === cue.id
      && clip.event_seq === cue.sequence));
}
class ShowmatchAudioOwner implements ShowmatchAudio {
  get music() { return this.owner.music; }
  private bid: BidAudio;
  private owner: StageAudio;
  private runtime: AudioRuntime | null = null;
  private frame: ShowmatchAudioFrame | null = null;
  private handles = new Set<SoundHandle>();
  private issue = false;
  private notice = false;
  private listeners = new Set<() => void>();
  constructor(private options: AudioOptions) {
    this.bid = new BidAudio(options.clock, options.voiceVolume ?? .9);
    this.owner = createStageAudio({ ...options, audioFactory: () => this.open() });
  }
  private open(): AudioRuntime {
    const factory = this.options.audioFactory ?? (() =>
      createBrowserAudio(readShowmatchAudio));
    const runtime = factory();
    this.issue = false;
    this.runtime = runtime;
    this.bid.attach(runtime, () => {
      this.issue = true; this.notice = true;
      this.listeners.forEach((listener) => listener());
    });
    return runtime;
  }
  getSnapshot = () => {
    const snapshot = this.owner.getSnapshot();
    if (this.notice) return Object.freeze({ ...snapshot, issue: AUDIO_FAILURE });
    return snapshot;
  };
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    const unsubscribe = this.owner.subscribe(listener);
    return () => { this.listeners.delete(listener); unsubscribe(); };
  };
  enable = (event: Pick<Event, "isTrusted" | "type">) => {
    if (!event.isTrusted || event.type !== "click") return Promise.resolve();
    if (!this.options.audioFactory && (!(event instanceof Event)
      || navigator.userActivation?.isActive !== true)) return Promise.resolve();
    this.notice = false;
    return this.owner.enable(event);
  };
  update(frame: ShowmatchAudioFrame): void {
    if (this.issue) this.issue = false;
    const previous = this.frame;
    const changed = reset(previous, frame);
    if (changed || !frame.playing) this.clear();
    this.owner.update(playFrame(frame));
    const enabled = this.getSnapshot().mode === "enabled";
    this.bid.update(frame, enabled);
    if (previous && !changed && enabled && frame.playing)
      this.playEndpoint(previous, frame);
    this.frame = frame;
  }
  private playEndpoint(previous: ShowmatchAudioFrame, next: ShowmatchAudioFrame) {
    try {
      for (const cue of endpointCues(previous, next, this.options)) {
        if (!this.runtime || this.handles.size >= 2) break;
        const handle = this.runtime.cue(cue.name,
          audioVolume(this.options.effectsVolume ?? .5), next.rate);
        this.handles.add(handle);
        void handle.ended.then(() => this.handles.delete(handle));
      }
    } catch { this.issue = true; this.notice = true; }
  }
  private clear(): void {
    this.handles.forEach((handle) => handle.stop()); this.handles.clear();
  }
  mute = () => {
    this.clear(); this.bid.dispose(); this.owner.mute(); this.runtime = null;
  };
  dispose = () => {
    this.clear(); this.bid.dispose(); this.owner.dispose(); this.runtime = null;
    this.frame = null;
    this.listeners.clear();
  };
}
export function createShowmatchAudio(options: AudioOptions = {}): ShowmatchAudio {
  return new ShowmatchAudioOwner(options);
}
