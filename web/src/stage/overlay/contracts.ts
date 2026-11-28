/** Read-only stage boundaries; the generated v0.6 schema remains authoritative. */
import Ajv2020 from "ajv/dist/2020.js";
import schema from "../../shared/contracts.schema.json";
import type { Timeline, WsMessage } from "../../shared/types";
import { evaluate } from "../../timeline/evaluate";

const ajv = new Ajv2020({ strict: false, strictNumbers: true });
ajv.addSchema(schema, "stage-contracts");
const timelineShape = ajv.compile<Timeline>({ $ref: "stage-contracts#/$defs/Timeline" });
const messageShape = ajv.compile<WsMessage>({ $ref: "stage-contracts#/$defs/WsMessage" });
export type StageMessage = Exclude<WsMessage, { type: "event" }>;
export interface TimelineIdentity { game_id: string; timeline_rev: number }
export type TimelineLoader = (
  identity: Readonly<TimelineIdentity>, signal: AbortSignal,
) => Promise<Timeline>;

export function identityKey(identity: TimelineIdentity): string {
  return JSON.stringify([identity.game_id, identity.timeline_rev]);
}

/** Extra keys and nonfinite numbers are rejected before state reaches the clock. */
export function decodeStageMessage(data: unknown): StageMessage | null {
  if (typeof data !== "string") return null;
  try {
    const value: unknown = JSON.parse(data);
    if (!messageShape(value) || value.type === "event") return null;
    return value;
  } catch { return null; }
}

/** Check structural and local presentation invariants, without replaying events. */
function validPresentation(value: Timeline): boolean {
  if (new Set(value.seats.map((seat) => seat.seat)).size !== 3) return false;
  for (const clip of value.clips) {
    if (clip.track !== "overlay") continue;
    const payload = clip.payload;
    if ((payload.turn_id === null) !== (payload.seat === null)) return false;
    if (!["PLAYING", "SUSPENDED"].includes(payload.status)
      && payload.turn_id !== null) return false;
    if (Object.entries(payload.hands).some(([seat, hand]) =>
      hand.length !== payload.cards_left[seat as "0" | "1" | "2"])) return false;
  }
  evaluate(value, 0);
  return true;
}

export function isStageTimeline(value: unknown): value is Timeline {
  try {
    return timelineShape(value) && validPresentation(value);
  } catch { return false; }
}
