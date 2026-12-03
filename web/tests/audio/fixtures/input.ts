/** Synthetic local timeline; no match, service or ledger is accessed. */
import type { Clip, Timeline } from "../../../src/shared/types";

export function makeTimeline(clips: Clip[] = []): Timeline {
  return {
    game_id: "audio-fixture", rev: 1, duration_ms: 12000, markers: [],
    seats: [0, 1, 2].map((seat) => ({
      seat, agent_id: `local-${seat}`, character: "local", voice: "offline",
      display_name: `本地角色${seat + 1}`,
    })) as Timeline["seats"],
    clips: [{ id: "overlay", event_seq: 0, start_ms: 0, duration_ms: 12000,
      track: "overlay", payload: {
        status: "PLAYING", landlord_seat: 0, turn_id: 1, seat: 0,
        hands: { "0": "3", "1": "4", "2": "5" },
        cards_left: { "0": 1, "1": 1, "2": 1 }, last_move: null,
        scores: [0, 0, 0],
      } }, ...clips],
  };
}

export function voiceClip(overrides: Partial<Clip> = {}): Clip {
  return {
    id: "voice", event_seq: 1, start_ms: 100, duration_ms: 2000,
    track: "audio:0", payload: {
      src: "/media/audio/fixture-voice.wav", envelope: "/media/audio/unused.env.json",
    }, ...overrides,
  } as Clip;
}
