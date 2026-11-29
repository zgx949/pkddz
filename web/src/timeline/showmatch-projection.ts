/** Engine-to-physical display projection, after canonical validation/evaluation. */
import type { CameraPreset, Clip, SeatIndex, SeatPresentation,
  ShowmatchMapping, ShowmatchRosterSeat } from "../shared/types";
import { immutableCopy, type Immutable, type StageState } from "./state";
export function physicalPreset(preset: CameraPreset, mapping: ShowmatchMapping) {
  if (!preset.startsWith("closeup_")) return preset;
  return `closeup_${mapping[Number(preset.at(-1))]!}` as CameraPreset;
}
export function physicalClip(clip: Immutable<Clip>, mapping: ShowmatchMapping): Clip {
  const seat = mapping[Number(clip.track.at(-1))] ?? 0;
  const animations = ["anim:0", "anim:1", "anim:2"] as const;
  const voices = ["audio:0", "audio:1", "audio:2"] as const;
  if (clip.track === "subtitle") return { ...clip,
    payload: { ...clip.payload, seat: mapping[clip.payload.seat] } };
  if (clip.track === "camera") return { ...clip, payload: { ...clip.payload,
    preset: physicalPreset(clip.payload.preset, mapping) } };
  if (clip.track === "anim:0" || clip.track === "anim:1" || clip.track === "anim:2")
    return { ...clip, track: animations[seat] };
  if (clip.track === "audio:0" || clip.track === "audio:1" || clip.track === "audio:2")
    return { ...clip, track: voices[seat] };
  return clip as unknown as Clip;
}
function seatRecord<T>(record: Readonly<Record<"0" | "1" | "2", T>>,
  mapping: ShowmatchMapping): Record<"0" | "1" | "2", T> {
  const output = {} as Record<"0" | "1" | "2", T>;
  ([0, 1, 2] as const).forEach((seat) => { output[mapping[seat]] = record[seat]; });
  return output;
}
export function physicalPlay(state: StageState, mapping: ShowmatchMapping): StageState {
  const overlay = state.overlay;
  let last = overlay.last_move;
  if (last) last = { ...last, seat: mapping[last.seat] };
  let seat = overlay.seat;
  if (seat !== null) seat = mapping[seat];
  const characters = state.characters.map((character) => ({ ...character,
    seat: mapping[character.seat], clip: mapOptional(character.clip, mapping),
  })).sort((left, right) => left.seat - right.seat);
  const scores: [number, number, number] = [0, 0, 0];
  ([0, 1, 2] as const).forEach((index) => {
    scores[mapping[index]] = overlay.scores[index];
  });
  return immutableCopy({ ...state, overlay: { ...overlay, seat, last_move: last,
    landlord_seat: mapping[overlay.landlord_seat],
    hands: seatRecord(overlay.hands, mapping), scores,
    cards_left: seatRecord(overlay.cards_left, mapping),
  }, characters, camera: { ...state.camera,
    preset: physicalPreset(state.camera.preset, mapping),
    previousPreset: physicalPreset(state.camera.previousPreset, mapping),
    clip: mapOptional(state.camera.clip, mapping),
  }, audio: state.audio.map((item) => ({ ...item, seat: mapping[item.seat],
    clip: physicalClip(item.clip, mapping) })),
  subtitles: state.subtitles.map((item) => ({ ...item,
    clip: physicalClip(item.clip, mapping) })),
  }) as unknown as StageState;
}
function mapOptional<T>(clip: T | null,
  mapping: ShowmatchMapping): T | null {
  if (clip === null) return null;
  return physicalClip(clip as Immutable<Clip>, mapping) as T;
}
export function physicalSeats(roster: readonly Immutable<ShowmatchRosterSeat>[]) {
  return immutableCopy(roster.map((seat): SeatPresentation => ({
    seat: seat.physical_seat as SeatIndex, agent_id: seat.participant_id,
    display_name: seat.display_name, character: seat.provider, voice: "",
  })));
}
