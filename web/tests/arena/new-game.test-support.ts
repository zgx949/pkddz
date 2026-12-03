/** Real backend facts with an explicit after-Dealt interval for transport tests. */
import type { Clip } from "../../src/shared/types";
import { sample } from "../table/overlay/test-support";
import { fakeApi, live, status } from "./test-support";

export function openingTimeline(duration = 1800, name = "base") {
  const source = sample(name);
  const timeline = structuredClone(source.timeline);
  if (duration === 0) return timeline;
  const first = timeline.clips.find((clip) => clip.track === "overlay");
  if (!first || first.track !== "overlay") throw new Error("Missing initial facts");
  timeline.clips.forEach((clip) => {
    clip.start_ms += duration;
  });
  timeline.duration_ms += duration;
  timeline.clips.unshift(
    {
      id: "opening:overlay",
      event_seq: 1,
      track: "overlay",
      start_ms: 0,
      duration_ms: duration,
      payload: {
        ...first.payload,
        status: "DEALT",
        turn_id: null,
        seat: null,
        last_move: null,
      },
    },
    {
      id: "opening:camera",
      event_seq: 1,
      track: "camera",
      start_ms: 0,
      duration_ms: duration,
      payload: { preset: "top", transition_ms: 300 },
    },
    {
      id: "opening:pause:after",
      event_seq: 1,
      track: "pause",
      start_ms: 0,
      duration_ms: duration,
      payload: {},
    },
  );
  return timeline;
}
export function gameStatus(game: string) {
  return status({ active_game_id: game, status: "running" });
}
export function createApi() {
  const api = fakeApi();
  api.live = async (game) => {
    const value = live();
    value.game_id = game;
    value.state.game_id = game;
    value.timeline!.game_id = game;
    return value;
  };
  return api;
}
export function initialDeal(name = "base") {
  const dealt = sample(name).events.find((event) => event.type === "Dealt");
  if (!dealt || dealt.type !== "Dealt") throw new Error("Missing real deal");
  return dealt.payload;
}
export function nonempty(clips: Clip[]): [Clip, ...Clip[]] {
  const [first, ...rest] = clips;
  if (!first) throw new Error("Expected timeline clips");
  return [first, ...rest];
}
