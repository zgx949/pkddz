/** Dev-only, independently seekable HUD fixture; not mounted by the arena app. */
import { useState } from "react";
import { createRoot } from "react-dom/client";
import { ArenaTable } from "../../../src/table/broadcast/ArenaTable";
import { buildHudFacts } from "../../../src/arena/view/hud-facts";
import type { ArenaPlaybackState } from "../../../src/arena/view/playback";
import { ArenaPage } from "../../../src/pages/ArenaPage";
import { evaluate } from "../../../src/timeline/evaluate";
import { fixtureLive, fixtureSample } from "./hud-fixture-data";
import type { HudFacts } from "../../../src/table/overlay/hud-facts";
import "../../../src/styles.css";
import "../../../src/controls/arena/arena.css";
import "../../../src/controls/arena/transport.css";
const query = new URLSearchParams(location.search);
const source = fixtureSample(query.get("sample") ?? "base");
if (query.has("long")) {
  source.timeline.seats[0]!.display_name = "DeepSeek 超长中文模型名称 / model-20261129";
}
function HudFixture() {
  const [time, setTime] = useState(Number(query.get("time") ?? 0));
  const [mount, setMount] = useState(0);
  const view: ArenaPlaybackState = { timeline: source.timeline,
    state: evaluate(source.timeline, time), time, mode: "replay", playing: false,
    rate: 1, camera: "wide", presentationRate: 1, seekCommandId: 0 };
  const hud: HudFacts = buildHudFacts(view, fixtureLive(source));
  if (view.state?.overlay.seat !== null && view.state?.overlay.seat !== undefined) {
    hud.turnTimer = { seat: view.state.overlay.seat, remainingMs: 9800,
      maxMs: 120000, frozen: true };
  }
  Object.assign(window, { hudSeek: setTime,
    hudRemount: () => setMount((key) => key + 1) });
  return <main className="arena-screen" style={{ padding: 0, minHeight: "100vh" }}>
    <ArenaTable key={mount} view={view} hud={hud} />
  </main>;
}
const root = document.getElementById("root");
if (!root) throw new Error("Missing fixture root");
let content = <HudFixture />;
if (query.has("home")) content = <ArenaPage />;
createRoot(root).render(content);
