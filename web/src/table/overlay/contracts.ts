/** Read-only stage boundaries; the generated v0.6 schema remains authoritative. */
import Ajv2020 from "ajv/dist/2020.js";
import schema from "../../shared/contracts.schema.json";
import type { Timeline, WsMessage } from "../../shared/types";
import { evaluate } from "../../timeline/evaluate";
import { isFiniteJson } from "../frame/json-data";
import { validPresentation } from "./presentation";

const ajv = new Ajv2020({ strict: false, strictNumbers: true, ownProperties: true });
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

/** Validate pure JSON, schema and Q017 before any caching or evaluation. */
export function isStageTimeline(value: unknown): value is Timeline {
  try {
    if (!isFiniteJson(value) || !timelineShape(value) || !validPresentation(value)) return false;
    evaluate(value, 0);
    return true;
  } catch { return false; }
}
