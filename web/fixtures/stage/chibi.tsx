/** Local-only StagePage harness for owned images, WebGL failures and seek tests. */
import { createRoot } from "react-dom/client";
import type { CameraPreset } from "../../src/shared/types";
import type { StageSocket } from "../../src/table/frame/sync";
import { StagePage } from "../../src/pages/StagePage";
import { chibiTimeline } from "./chibi-data";
import "../../src/styles.css";

class ChibiSocket implements StageSocket {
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

const timeline = chibiTimeline();
const socket = new ChibiSocket();
const factory = () => socket;
const loader = async () => timeline;
const root = createRoot(document.getElementById("root")!);
root.render(<StagePage search="?render=1" loader={loader} socket={factory} />);
Object.assign(window, { t75Demo: {
  load() {
    socket.message({ type: "load", game_id: timeline.game_id,
      timeline_rev: timeline.rev });
  },
  camera(camera: CameraPreset | null) {
    socket.message({ type: "camera_override", camera });
  },
  unmount() { root.unmount(); },
} });
