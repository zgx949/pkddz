/** Offline synthetic animation matrix; identities describe appearance only. */
import type { AnimName, FxName, Timeline } from "../../src/shared/types";
import raw from "../../tests/timeline/fixtures/backend-samples.json";

/** Every motion and effect remains an ordinary evaluated timeline clip. */
export function chibiTimeline(): Timeline {
  const samples = raw as unknown as Record<string, { timeline: Timeline }>;
  const timeline = structuredClone(samples.base!.timeline);
  timeline.duration_ms = 15000;
  timeline.seats.forEach((seat, index) => {
    seat.agent_id = ["deepseek", "claude", "gemini"][index]!;
    seat.character = seat.agent_id;
    seat.display_name = ["DeepSeek", "Claude", "Gemini"][index]!;
  });
  const overlay = timeline.clips.find((clip) => clip.track === "overlay")!;
  timeline.clips = [{ ...overlay, start_ms: 0, duration_ms: 15000 }];
  const motions: AnimName[] = [
    "idle", "think", "play_card", "smug", "shocked", "win", "lose",
  ];
  motions.forEach((anim, index) => {
    const tracks = ["anim:0", "anim:1", "anim:2"] as const;
    [0, 1, 2].forEach((seat) => timeline.clips.push({
      id: `motion:${seat}:${index}`, event_seq: index + 1,
      track: tracks[seat]!, start_ms: index * 1000,
      duration_ms: 1000, payload: { anim },
    }));
  });
  const effects: FxName[] = [
    "bomb", "rocket", "plane", "spring", "alert_two", "alert_one",
  ];
  effects.forEach((fx, index) => timeline.clips.push({ id: `effect:${index}`,
    event_seq: index + 1, track: "fx", start_ms: 7000 + index * 1000,
    duration_ms: 900, payload: { fx } }));
  timeline.clips.push({ id: "subtitle", event_seq: 0, track: "subtitle", start_ms: 0,
    duration_ms: 15000, payload: { seat: 0, text: "显式时间驱动 · 原创立绘外观" } });
  return timeline;
}
