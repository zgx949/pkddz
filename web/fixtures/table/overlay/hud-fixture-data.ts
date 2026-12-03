/** Isolated visual fixture built exclusively from checked-in backend event samples. */
import raw from "../../../tests/timeline/fixtures/backend-samples.json";
import type { BackendSample } from "../../../tests/timeline/test-samples";
import { refereeView } from "../../../src/shared/contract-samples";
import type { ArenaLive } from "../../../src/arena/session/types";
const samples = raw as unknown as Record<string, BackendSample>;
export function fixtureSample(name: string): BackendSample {
  const value = samples[name];
  if (!value) throw new Error(`Unknown fixture ${name}`);
  return structuredClone(value);
}
export function fixtureLive(sample: BackendSample): ArenaLive | null {
  const dealt = sample.events.find((event) => event.type === "Dealt");
  if (!dealt || dealt.type !== "Dealt") return null;
  const hands = Object.fromEntries(dealt.payload.hands.map((ids, seat) =>
    [String(seat), [...ids]]));
  const history = sample.events.filter((event) => event.type === "ActionPlayed");
  history.forEach((event) => {
    if (event.type !== "ActionPlayed") return;
    const seat = String(event.payload.seat);
    hands[seat] = hands[seat]!.filter((id) => !event.payload.card_ids.includes(id));
  });
  return { game_id: sample.timeline.game_id, status: "paused",
    timeline: sample.timeline,
    seq: Math.max(...sample.events.map((event) => event.seq)), calls: 0,
    cost_usd: "0", error: null, thinking_seat: null,
    state: { ...structuredClone(refereeView), game_id: sample.timeline.game_id,
      hands, bottom_cards: [...dealt.payload.bottom],
      history: JSON.parse(JSON.stringify(history)) } };
}
