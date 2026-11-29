/** Independent S2 decoder; legacy referee JSON is validated as unknown first. */
import Ajv2020 from "ajv/dist/2020.js";
import schema from "../../shared/contracts.schema.json";
import type { RefereeView, ShowmatchCreate, ShowmatchLive,
  ShowmatchServiceStatus, ShowmatchStatus } from "../../shared/types";
import { isGameId } from "../game-id";
import { isFiniteJson } from "../../stage/overlay/json-data";
import { isShowmatchTimeline, validBidOverlay,
  natural } from "../../timeline/showmatch-validation";
const ajv = new Ajv2020({ strict: false, strictNumbers: true, ownProperties: true });
ajv.addSchema(schema, "showmatch-api");
function validator<T>(name: string) {
  return ajv.compile<T>({ $ref: `showmatch-api#/$defs/${name}` });
}
const liveShape = validator<ShowmatchLive>("ShowmatchLive");
const statusShape = validator<ShowmatchStatus>("ShowmatchStatus");
const serviceShape = validator<ShowmatchServiceStatus>("ShowmatchServiceStatus");
const createShape = validator<ShowmatchCreate>("ShowmatchCreate");
const refereeShape = validator<RefereeView>("RefereeView");
export class ShowmatchError extends Error {
  constructor(message: string, readonly code = 0,
    readonly rejected = false) { super(message); }
}
export function decodeService(value: unknown): ShowmatchServiceStatus {
  if (!isFiniteJson(value) || !serviceShape(value))
    throw new ShowmatchError("叫抢服务状态格式不正确");
  if (value.active) decodeStatus(value.active);
  return value;
}
export function decodeStatus(value: unknown): ShowmatchStatus {
  if (!isFiniteJson(value) || !statusShape(value) || !isGameId(value.game_id))
    throw new ShowmatchError("叫抢控制回执格式不正确");
  if (value.cursor && (!natural(value.cursor.journal_seq)
    || (value.cursor.engine_seq !== null && !natural(value.cursor.engine_seq))))
    throw new ShowmatchError("叫抢游标无效");
  return value;
}
function withinCursor(live: ShowmatchLive): boolean {
  if (!live.timeline) return true;
  const cursor = live.cursor;
  if (!cursor) return false;
  return live.timeline.segments.every((segment) => {
    if (segment.kind === "bid") return segment.clips.every((clip) =>
      clip.source.seq <= cursor.journal_seq);
    const engine = cursor.engine_seq;
    return engine !== null && segment.timeline.clips.every((clip) =>
      clip.event_seq <= engine);
  });
}
export function decodeLive(value: unknown, game: string): ShowmatchLive {
  if (!isFiniteJson(value) || !liveShape(value) || value.game_id !== game)
    throw new ShowmatchError("叫抢直播响应格式不正确");
  decodeStatus({ game_id: value.game_id, mode_id: value.mode_id,
    status: value.status, cursor: value.cursor });
  if (!value.roster.every((seat, index) => seat.physical_seat === index)
    || !natural(value.calls)) throw new ShowmatchError("物理席或调用数无效");
  if (value.bid_view && !validBidOverlay(value.bid_view))
    throw new ShowmatchError("叫抢快照不一致");
  if (value.engine_to_physical && new Set(value.engine_to_physical).size !== 3)
    throw new ShowmatchError("物理席映射不是双射");
  if (value.play_view && (!refereeShape(value.play_view)
    || value.play_view.game_id !== game)) throw new ShowmatchError("正式投影无效");
  if (value.timeline && (!isShowmatchTimeline(value.timeline)
    || value.timeline.game_id !== game)) throw new ShowmatchError("双阶段时间轴无效");
  if (!withinCursor(value)) throw new ShowmatchError("时间轴来源超出已确认游标");
  return value;
}
export function validCreate(value: unknown): value is ShowmatchCreate {
  return isFiniteJson(value) && createShape(value);
}
