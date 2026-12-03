/** Test-only sequential player: processes start/end edges and integrates clocks. */
import type {
  AnimName, CameraPreset, Clip, OverlayPayload, SeatIndex,
} from "../../src/shared/types";
import type { Immutable, StageState } from "../../src/timeline/state";

interface RunningClip {
  clip: Clip;
  elapsed: number;
}

interface Edge {
  time: number;
  clip: Clip;
  kind: "end" | "start";
}

export interface ComparedState {
  overlay: Immutable<OverlayPayload>;
  animations: { anim: AnimName; progress: number }[];
  camera: { preset: CameraPreset; previousPreset: CameraPreset; progress: number };
  audio: { id: string; offset: number }[];
  subtitles: string[];
  effects: string[];
  soundEffects: string[];
  pauses: string[];
}

/** Narrow projection forces explicit AC-10 comparisons of every state dimension. */
export function observed(state: StageState): ComparedState {
  return {
    overlay: state.overlay,
    animations: state.characters.map((character) => ({
      anim: character.anim, progress: character.progress,
    })),
    camera: {
      preset: state.camera.preset, previousPreset: state.camera.previousPreset,
      progress: state.camera.transitionProgress,
    },
    audio: state.audio.map((audio) => ({ id: audio.clip.id, offset: audio.offsetMs })),
    subtitles: state.subtitles.map((item) => item.clip.id),
    effects: state.effects.map((item) => item.clip.id),
    soundEffects: state.soundEffects.map((item) => item.clip.id),
    pauses: state.pauses.map((item) => item.clip.id),
  };
}

function edgeOrder(left: Edge, right: Edge): number {
  if (left.time !== right.time) return left.time - right.time;
  if (left.kind !== right.kind) {
    if (left.kind === "end") return -1;
    return 1;
  }
  if (left.clip.event_seq !== right.clip.event_seq) {
    return left.clip.event_seq - right.clip.event_seq;
  }
  if (left.clip.id < right.clip.id) return -1;
  if (left.clip.id > right.clip.id) return 1;
  return 0;
}

/** Forward-only; never calls evaluate or its interval/order/envelope helpers. */
export class SequentialReference {
  private time = 0;
  private cursor = 0;
  private readonly edges: Edge[];
  private readonly active = new Map<string, RunningClip>();
  private readonly commands = new Map<string, RunningClip>();
  private previousCamera: CameraPreset = "wide";
  private overlay: OverlayPayload | undefined;

  constructor(clips: readonly Clip[]) {
    this.edges = clips.flatMap((clip): Edge[] => [
      { time: clip.start_ms, clip, kind: "start" },
      { time: clip.start_ms + clip.duration_ms, clip, kind: "end" },
    ]).sort(edgeOrder);
  }

  private advance(time: number): void {
    const difference = time - this.time;
    this.commands.forEach((command) => { command.elapsed += difference; });
    this.active.forEach((command) => { command.elapsed += difference; });
    this.time = time;
  }

  private process(edge: Edge): void {
    if (edge.kind === "end") {
      this.active.delete(edge.clip.id);
      return;
    }
    const clip = edge.clip;
    if (clip.duration_ms > 0) this.active.set(clip.id, { clip, elapsed: 0 });
    if (clip.track === "overlay") this.overlay = clip.payload;
    if (clip.track === "camera") {
      const previous = this.commands.get("camera");
      if (previous?.clip.track === "camera") {
        this.previousCamera = previous.clip.payload.preset;
      }
    }
    this.commands.set(clip.track, { clip, elapsed: 0 });
  }

  private animation(seat: SeatIndex): { anim: AnimName; progress: number } {
    const command = this.commands.get(`anim:${seat}`);
    if (command === undefined) return { anim: "idle", progress: 0 };
    const { clip, elapsed } = command;
    if (clip.track !== "anim:0" && clip.track !== "anim:1" && clip.track !== "anim:2") {
      throw new Error("Wrong reference animation track");
    }
    if (elapsed >= clip.duration_ms) {
      if (clip.payload.anim === "win" || clip.payload.anim === "lose") {
        return { anim: clip.payload.anim, progress: 1 };
      }
      return { anim: "idle", progress: 0 };
    }
    return { anim: clip.payload.anim, progress: elapsed / clip.duration_ms };
  }

  private camera(): ComparedState["camera"] {
    const command = this.commands.get("camera");
    if (command === undefined || command.clip.track !== "camera") {
      return { preset: "wide", previousPreset: "wide", progress: 1 };
    }
    const transition = command.clip.payload.transition_ms;
    let progress = 1;
    if (transition > command.elapsed) progress = command.elapsed / transition;
    return {
      preset: command.clip.payload.preset,
      previousPreset: this.previousCamera, progress,
    };
  }

  private activeTrack(track: Clip["track"]): RunningClip[] {
    return [...this.active.values()].filter((item) => item.clip.track === track)
      .sort((left, right) => edgeOrder(
        { time: left.clip.start_ms, clip: left.clip, kind: "start" },
        { time: right.clip.start_ms, clip: right.clip, kind: "start" },
      ));
  }

  private ids(track: Clip["track"]): string[] {
    return this.activeTrack(track).map((item) => item.clip.id);
  }

  /** Consume all intervening edges; elapsed clocks are advanced from previous state. */
  at(time: number): ComparedState {
    if (time < this.time) throw new Error("Sequential reference cannot seek backwards");
    let edge = this.edges[this.cursor];
    while (edge !== undefined && edge.time <= time) {
      this.advance(edge.time);
      this.process(edge);
      this.cursor += 1;
      edge = this.edges[this.cursor];
    }
    this.advance(time);
    if (this.overlay === undefined) throw new Error("No reference overlay");
    return {
      overlay: this.overlay,
      animations: [this.animation(0), this.animation(1), this.animation(2)],
      camera: this.camera(),
      audio: [...this.activeTrack("audio:0"), ...this.activeTrack("audio:1"),
        ...this.activeTrack("audio:2")].sort((left, right) =>
        left.clip.start_ms - right.clip.start_ms
        || left.clip.event_seq - right.clip.event_seq
        || compareIds(left.clip.id, right.clip.id),
      ).map((item) => ({ id: item.clip.id, offset: item.elapsed })),
      subtitles: this.ids("subtitle"), effects: this.ids("fx"),
      soundEffects: this.ids("sfx"), pauses: this.ids("pause"),
    };
  }
}

function compareIds(left: string, right: string): number {
  if (left < right) return -1;
  if (left > right) return 1;
  return 0;
}
