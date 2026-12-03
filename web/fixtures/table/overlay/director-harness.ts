/** Browser-only acceptance fixture. Requires an explicitly configured local WS relay. */
import type { PlayheadMessage, Timeline } from "../../../src/shared/types";
import raw from "../../../tests/timeline/fixtures/backend-samples.json";

const samples = raw as unknown as Record<string, { timeline: Timeline }>;
let timeline = samples.set_taunt!.timeline;
const windows = new Set<Window>();
const socket = new WebSocket(`${location.origin.replace("http", "ws")}/ws/sync?role=director`, "pkddz-sync.v1");
function status(text: string): void { document.querySelector("#status")!.textContent = text; }
socket.addEventListener("open", () => status("模拟 WS relay 已连接"));
socket.addEventListener("error", () => status("缺少模拟 relay；不能冒称真实联调"));
function sendTimeline(target: Window): void {
  target.postMessage({ type: "pkddz:stage:timeline", version: 1,
    game_id: timeline.game_id, timeline_rev: timeline.rev, timeline }, location.origin);
}
function playhead(patch: Partial<PlayheadMessage> = {}): void {
  socket.send(JSON.stringify({ type: "playhead", game_id: timeline.game_id,
    timeline_rev: timeline.rev, playing: false, t_ms: 1500,
    rate: 1, sent_at: Date.now(), ...patch }));
}
window.addEventListener("message", (event: MessageEvent) => {
  if (event.origin !== location.origin || !windows.has(event.source as Window)) return;
  const data: unknown = event.data;
  if (!data || typeof data !== "object") return;
  if (Object.keys(data).sort().join(",") !== "game_id,timeline_rev,type,version") return;
  const message = data as Record<string, unknown>;
  if (message.type !== "pkddz:stage:ready" || message.version !== 1) return;
  sendTimeline(event.source as Window);
  socket.send(JSON.stringify({ type: "load", game_id: timeline.game_id, timeline_rev: timeline.rev }));
  playhead(); status(`已交付 ${timeline.game_id} rev ${timeline.rev}`);
});
function open(render: boolean): void {
  const target = window.open(render ? "/stage?render=1" : "/stage", render ? "t31-render" : "t31-preview");
  if (target !== null) windows.add(target);
}
document.querySelector("#preview")!.addEventListener("click", () => open(false));
document.querySelector("#render")!.addEventListener("click", () => open(true));
const harness = {
  playhead,
  sample(name: string): void {
    const next = samples[name];
    if (next === undefined) throw new Error(`Missing sample ${name}`);
    timeline = { ...next.timeline, game_id: `${next.timeline.game_id}-${name}` };
    windows.forEach((target) => { if (!target.closed) sendTimeline(target); });
    socket.send(JSON.stringify({ type: "load", game_id: timeline.game_id, timeline_rev: timeline.rev }));
    playhead({ t_ms: 0 });
  },
};
Object.assign(window, { t31Harness: harness });
