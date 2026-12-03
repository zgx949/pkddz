/** Local-only synthetic StagePage harness: no server, credentials, or model calls. */
import { createRoot } from "react-dom/client";
import type { AnimName, CameraPreset, FxName, Timeline } from "../../src/shared/types";
import raw from "../../tests/timeline/fixtures/backend-samples.json";
import type { StageSocket } from "../../src/table/frame/sync";
import { StagePage } from "../../src/pages/StagePage";
import "../../src/styles.css";

function syntheticTimeline(): Timeline {
  const samples = raw as unknown as Record<string, { timeline: Timeline }>;
  const timeline = structuredClone(samples.base!.timeline);
  const overlay = timeline.clips.find((clip) => clip.track === "overlay")!;
  timeline.duration_ms = 10000;
  timeline.clips = [{ ...overlay, start_ms: 0, duration_ms: 10000 }];
  const motions: AnimName[] = [
    "idle", "think", "play_card", "smug", "shocked", "win", "lose",
  ];
  motions.forEach((anim, index) => {
    timeline.clips.push({ id: `motion:${index}`, event_seq: index + 1, track: "anim:0",
      start_ms: index * 1000, duration_ms: 1000, payload: { anim } });
  });
  const cameras: CameraPreset[] = [
    "wide", "top", "closeup_0", "closeup_1", "closeup_2",
  ];
  cameras.forEach((preset, index) => timeline.clips.push({ id: `camera:${index}`,
    event_seq: index + 1, track: "camera", start_ms: index * 1000, duration_ms: 1000,
    payload: { preset, transition_ms: 300 } }));
  const effects: FxName[] = [
    "bomb", "rocket", "plane", "spring", "alert_two", "alert_one",
  ];
  effects.forEach((fx, index) => timeline.clips.push({ id: `effect:${index}`,
    event_seq: index + 1, track: "fx", start_ms: index * 1000, duration_ms: 900,
    payload: { fx } }));
  timeline.clips.push({ id: "subtitle", event_seq: 0, track: "subtitle", start_ms: 0,
    duration_ms: 10000, payload: { seat: 0, text: "程序化占位舞台 · 确定性镜头与动作" } });
  return timeline;
}

let timeline = syntheticTimeline();
class SmokeSocket implements StageSocket {
  listeners = new Map<string, Set<(event: MessageEvent) => void>>();
  addEventListener(type: string, callback: (event: MessageEvent) => void): void {
    const listeners = this.listeners.get(type) ?? new Set();
    listeners.add(callback); this.listeners.set(type, listeners);
  }
  removeEventListener(type: string, callback: (event: MessageEvent) => void): void {
    this.listeners.get(type)?.delete(callback);
  }
  message(data: unknown): void {
    const event = new MessageEvent("message", { data: JSON.stringify(data) });
    this.listeners.get("message")?.forEach((callback) => callback(event));
  }
  close(): void { this.listeners.clear(); }
}
const socket = new SmokeSocket();
const factory = () => socket;
const loader = async () => timeline;
const root = createRoot(document.getElementById("root")!);
root.render(<StagePage search="?render=1" loader={loader} socket={factory} />);
Object.assign(window, { t32Smoke: {
  load() {
    socket.message({ type: "load", game_id: timeline.game_id,
      timeline_rev: timeline.rev });
  },
  sample(name: string) {
    const samples = raw as unknown as Record<string, { timeline: Timeline }>;
    const selected = samples[name];
    if (selected === undefined) throw new Error(`Unknown synthetic scenario: ${name}`);
    timeline = structuredClone(selected.timeline);
    timeline.game_id += `-smoke-${name}`;
    socket.message({ type: "load", game_id: timeline.game_id,
      timeline_rev: timeline.rev });
    return timeline.duration_ms;
  },
  camera(camera: CameraPreset | null) {
    socket.message({ type: "camera_override", camera });
  },
  unmount() { root.unmount(); },
} });
