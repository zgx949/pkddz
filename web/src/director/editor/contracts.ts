/** Decode untrusted boundaries with the existing generated wire schema. */
import Ajv2020 from "ajv/dist/2020.js";
import schema from "../../shared/contracts.schema.json";
import type { Event, OverrideFile, Timeline, WsMessage } from "../../shared/types";
import { evaluate } from "../../timeline/evaluate";

const ajv = new Ajv2020({ strict: false, strictNumbers: true });
ajv.addSchema(schema, "director-contracts");
const validators = {
  Timeline: ajv.compile<Timeline>({
    $ref: "director-contracts#/$defs/Timeline",
  }),
  OverrideFile: ajv.compile<OverrideFile>({
    $ref: "director-contracts#/$defs/OverrideFile",
  }),
  WsMessage: ajv.compile<WsMessage>({
    $ref: "director-contracts#/$defs/WsMessage",
  }),
  Event: ajv.compile<Event>({ $ref: "director-contracts#/$defs/Event" }),
};

export class DirectorError extends Error {
  constructor(
    public readonly code: string,
    public readonly publication: "unpublished" | "uncertain" | null = null,
  ) {
    super(code);
  }
}

export function decodeTimeline(value: unknown): Timeline {
  if (!validators.Timeline(value)) throw new DirectorError("时间轴格式无效");
  const seats = new Set(value.seats.map((seat) => seat.seat));
  if (seats.size !== 3) throw new DirectorError("时间轴座位无效");
  for (const clip of value.clips) {
    if (clip.track !== "overlay") continue;
    const p = clip.payload;
    if (
      [0, 1, 2].some(
        (seat) =>
          p.hands[String(seat) as "0"].length !==
          p.cards_left[String(seat) as "0"],
      )
    ) {
      throw new DirectorError("时间轴手牌无效");
    }
    const active = p.status === "PLAYING" || p.status === "SUSPENDED";
    if (
      (p.turn_id === null) !== (p.seat === null) ||
      (!active && p.turn_id !== null) ||
      (p.status === "SUSPENDED" && p.turn_id === null)
    ) {
      throw new DirectorError("时间轴回合无效");
    }
    const terminal = p.status === "FINISHED" || p.status === "FORFEITED";
    if (
      (!terminal && p.scores.some((score) => score !== 0)) ||
      (terminal && !["2,-1,-1", "-2,1,1"].includes(p.scores.join(",")))
    ) {
      throw new DirectorError("时间轴正式分无效");
    }
  }
  evaluate(value, 0);
  return structuredClone(value);
}

export function decodeOverrides(value: unknown): OverrideFile {
  if (!validators.OverrideFile(value))
    throw new DirectorError("覆盖文件格式无效");
  return structuredClone(value);
}

export function decodeEvents(
  value: unknown,
  gameId: string,
  fromSeq = 0,
): Event[] {
  if (!Array.isArray(value)) throw new DirectorError("事件格式无效");
  let previous = fromSeq - 1;
  for (const event of value) {
    if (
      !validators.Event(event) ||
      event.game_id !== gameId ||
      event.seq !== previous + 1
    ) {
      throw new DirectorError("事件格式无效");
    }
    previous = event.seq;
  }
  return structuredClone(value) as Event[];
}

export function decodeMessage(value: unknown): WsMessage {
  if (!validators.WsMessage(value)) throw new DirectorError("同步消息格式无效");
  if (value.type === "event" && value.game_id !== value.event.game_id) {
    throw new DirectorError("同步事件局号无效");
  }
  return value;
}

export function errorSummary(error: unknown): string {
  if (error instanceof DirectorError) return error.code;
  return "请求失败，请检查连接后重试";
}
