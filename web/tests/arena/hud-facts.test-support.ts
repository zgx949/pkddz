/** Real backend events supply concrete suit evidence for HUD regressions. */
import { refereeView } from "../../src/shared/contract-samples";
import type { Timeline } from "../../src/shared/types";
import { sample } from "../table/overlay/test-support";
import { evaluate } from "../../src/timeline/evaluate";
import type { ArenaPlaybackState } from "../../src/arena/view/playback";
import type { ArenaLive } from "../../src/arena/session/types";
export function hudFixture(name = "base") {
  const fixture = sample(name);
  const dealt = fixture.events.find((event) => event.type === "Dealt");
  if (!dealt || dealt.type !== "Dealt") throw new Error("Missing deal");
  const hands = Object.fromEntries(dealt.payload.hands.map((ids, seat) =>
    [String(seat), [...ids]]));
  const history = fixture.events.filter((event) => event.type === "ActionPlayed");
  history.forEach((event) => {
    if (event.type !== "ActionPlayed") return;
    const seat = String(event.payload.seat);
    hands[seat] = hands[seat]!.filter((id) => !event.payload.card_ids.includes(id));
  });
  const live: ArenaLive = {
    game_id: fixture.timeline.game_id, status: "running", timeline: fixture.timeline,
    seq: Math.max(...fixture.events.map((event) => event.seq)), calls: 0,
    cost_usd: "0", error: null, thinking_seat: 0,
    state: { ...structuredClone(refereeView), game_id: fixture.timeline.game_id,
      hands, bottom_cards: [...dealt.payload.bottom], turn_id: 1,
      budget: { time_left_ms: 12000, queries_left: 16, submits_left: 2 },
      history: JSON.parse(JSON.stringify(history)) },
  };
  return { fixture, live };
}
export function hudView(timeline: Timeline, time: number): ArenaPlaybackState {
  return { timeline, state: evaluate(timeline, time), mode: "live", playing: true,
    rate: 1, camera: null, time, presentationRate: 1, seekCommandId: 0 };
}
