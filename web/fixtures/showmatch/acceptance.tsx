/** Test-only real-table fixture, built as a separate external production entry. */
import { useState } from "react";
import { createRoot } from "react-dom/client";
import { showmatch_timeline,
  showmatch_stopped } from "../../src/shared/contract-samples";
import type { CameraPreset, ShowmatchTimeline, Timeline } from "../../src/shared/types";
import backend from "../../tests/timeline/fixtures/backend-samples.json";
import { evaluateShowmatch } from "../../src/timeline/showmatch-evaluate";
import { ShowmatchTable } from "../../src/table/broadcast/ShowmatchTable";
import type { ShowmatchPlaybackState } from "../../src/showmatch/view/playback";
import "../../src/controls/arena/arena.css";
import "../../src/controls/arena/transport.css";
import "../../src/controls/showmatch/showmatch.css";
declare global {
  interface Window {
    __s3Seek: (time: number, options?: { camera?: CameraPreset;
      stopped?: boolean;
      readonly?: boolean; longName?: boolean; error?: boolean;
      plane?: boolean }) => void;
    __s3Timeline?: ShowmatchTimeline;
  }
}
function fixtureTimeline(): ShowmatchTimeline {
  const result: ShowmatchTimeline = structuredClone(showmatch_timeline);
  const play = result.segments[1];
  if (play?.kind !== "play") throw new Error("Missing play");
  play.timeline = structuredClone(backend.base.timeline) as unknown as Timeline;
  play.timeline.game_id = result.game_id;
  play.duration_ms = play.timeline.duration_ms;
  result.duration_ms = play.start_ms + play.duration_ms;
  return result;
}
function Acceptance() {
  const [view, setView] = useState<ShowmatchPlaybackState>(() => ({
    timeline: fixtureTimeline(), state: null, mode: "replay", playing: false,
    rate: 1, time: 0, camera: null, seekCommandId: 0, presentationRate: 1,
  }));
  const [readonly, setReadonly] = useState(true);
  const [error, setError] = useState(false);
  window.__s3Seek = (time, options = {}) => {
    let timeline = fixtureTimeline();
    if (window.__s3Timeline) timeline = structuredClone(window.__s3Timeline);
    if (options.stopped) {
      timeline = structuredClone(showmatch_stopped);
    }
    if (options.longName) timeline.roster.forEach((seat) => {
      seat.display_name = "长名字选手中文与English重复重复重复重复重复";
    });
    addPlane(timeline, options.plane === true);
    setReadonly(options.readonly !== false); setError(options.error === true);
    setView({ timeline, state: evaluateShowmatch(timeline, time), mode: "replay",
      playing: false, rate: 1, time, camera: options.camera ?? null,
      seekCommandId: view.seekCommandId + 1, presentationRate: 1 });
  };
  let className = "arena-screen showmatch-screen";
  if (!readonly) className = "arena-shell showmatch-shell";
  let note = "只读大屏 · 对局进行中";
  if (error) note = "连接未确认，保留画面。长错误信息在窄状态条内换行，等待重新连接。";
  return <main className={className}><ShowmatchTable view={view} />
    {readonly && <div className="arena-screen-status"><p>{note}</p>
      <span>模型调用 0 次</span></div>}
  </main>;
}
function addPlane(timeline: ShowmatchTimeline, enabled: boolean): void {
  if (!enabled) return;
  const play = timeline.segments[1];
  if (play?.kind !== "play") return;
  play.timeline.clips.push({ id: "acceptance-plane", track: "fx", event_seq: 1,
    start_ms: 0, duration_ms: play.duration_ms, payload: { fx: "plane" } });
}
createRoot(document.getElementById("root")!).render(<Acceptance />);
