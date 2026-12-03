/** Pure JSON, wire-shape and presentation checks before evaluation. */
import Ajv2020 from "ajv/dist/2020.js";
import schema from "../shared/contracts.schema.json";
import type { OverlayPayload, Timeline } from "../shared/types";
import { evaluate } from "./evaluate";

export { compareClips, validatedTime } from "./evaluate";
export { TimelineEvaluationError } from "./state";

const ajv = new Ajv2020({ strict: false, strictNumbers: true, ownProperties: true });
ajv.addSchema(schema, "stage-contracts");
const timelineShape = ajv.compile<Timeline>({ $ref: "stage-contracts#/$defs/Timeline" });

/** Structured-clone input must contain only finite, own JSON data, without coercion. */
function dataChildren(value: object): unknown[] | null {
  const array = Array.isArray(value);
  const prototype = Object.getPrototypeOf(value);
  if (array && prototype !== Array.prototype) return null;
  if (!array && prototype !== null && prototype !== Object.prototype) return null;
  const keys = Reflect.ownKeys(value);
  if (array && keys.length !== value.length + 1) return null;
  const children: unknown[] = [];
  for (const key of keys) {
    if (array && key === "length") continue;
    if (typeof key !== "string") return null;
    const descriptor = Object.getOwnPropertyDescriptor(value, key);
    if (!descriptor?.enumerable || !("value" in descriptor)) return null;
    if (array && (!/^(0|[1-9][0-9]*)$/.test(key)
      || Number(key) >= value.length)) return null;
    children.push(descriptor.value);
  }
  return children;
}

function visit(value: unknown, ancestors: Set<object>): boolean {
  if (value === null || typeof value === "string" || typeof value === "boolean") return true;
  if (typeof value === "number") return Number.isFinite(value);
  if (typeof value !== "object" || ancestors.has(value)) return false;
  const children = dataChildren(value);
  if (children === null) return false;
  ancestors.add(value);
  const valid = children.every((child) => visit(child, ancestors));
  ancestors.delete(value);
  return valid;
}

/** No stringify/toJSON/getter calls: reject invalid objects instead of changing data. */
export function isFiniteJson(value: unknown): boolean {
  try { return visit(value, new Set()); } catch { return false; }
}

function validScores(payload: OverlayPayload): boolean {
  const [landlord, first, second] = payload.scores;
  if (payload.status !== "FINISHED" && payload.status !== "FORFEITED") {
    return landlord === 0 && first === 0 && second === 0;
  }
  // Q017 formal results have only these two tuples, independent of animations.
  return (landlord === 2 && first === -1 && second === -1)
    || (landlord === -2 && first === 1 && second === 1);
}

function validSnapshot(payload: OverlayPayload): boolean {
  if (payload.landlord_seat !== 0 || !validScores(payload)) return false;
  if ((payload.turn_id === null) !== (payload.seat === null)) return false;
  if (!["PLAYING", "SUSPENDED"].includes(payload.status)
    && payload.turn_id !== null) return false;
  if (payload.status === "SUSPENDED" && payload.turn_id === null) return false;
  const counts = Object.values(payload.cards_left);
  if (Object.entries(payload.hands).some(([seat, hand]) =>
    hand.length !== payload.cards_left[seat as "0" | "1" | "2"])) return false;
  if (payload.status === "CREATED") {
    return counts.every((count) => count === 0) && payload.last_move === null;
  }
  if (payload.status === "DEALT") {
    return payload.cards_left["0"] === 20 && payload.cards_left["1"] === 17
      && payload.cards_left["2"] === 17 && payload.last_move === null;
  }
  if (payload.status === "FINISHED") {
    const last = payload.last_move;
    return last !== null && payload.cards_left[last.seat] === 0;
  }
  // PLAYING may already have an empty winning hand before GameFinished arrives.
  return true;
}

export function validPresentation(value: Timeline): boolean {
  if (new Set(value.seats.map((seat) => seat.seat)).size !== 3) return false;
  return value.clips.every((clip) => clip.track !== "overlay"
    || validSnapshot(clip.payload));
}

/** Validate pure JSON, schema and Q017 before any caching or evaluation. */
export function isStageTimeline(value: unknown): value is Timeline {
  try {
    if (!isFiniteJson(value) || !timelineShape(value) || !validPresentation(value)) return false;
    evaluate(value, 0);
    return true;
  } catch { return false; }
}
