/** Same-origin calls only; writes are manual and never retried by transport. */
import type { ShowmatchCreate, ShowmatchLive, ShowmatchServiceStatus,
  ShowmatchStatus } from "../../shared/types";
import { ROLE_CREATE_ERROR, ROLE_INPUT_HELP, validRoles } from "../../controls/settings/role-plan";
import { createArenaApi } from "../arena/api";
import type { ArenaStatus, BudgetInput, Control } from "../../arena/session/types";
import { isGameId } from "../../arena/session/game-id";
import { decodeLive, decodeService, decodeStatus, ShowmatchError,
  validCreate } from "../../showmatch/session/decode";
export interface ShowmatchApi {
  status(signal: AbortSignal): Promise<ShowmatchServiceStatus>;
  config(signal: AbortSignal): Promise<ArenaStatus>;
  budget(input: BudgetInput, signal: AbortSignal): Promise<ArenaStatus>;
  reconcile(signal: AbortSignal): Promise<ArenaStatus>;
  live(game: string, signal: AbortSignal): Promise<ShowmatchLive>;
  create(input: ShowmatchCreate, signal: AbortSignal): Promise<ShowmatchStatus>;
  control(game: string, action: Control, signal: AbortSignal): Promise<ShowmatchStatus>;
}
async function request(fetcher: typeof fetch, path: string,
  signal: AbortSignal, payload?: object): Promise<unknown> {
  const init: RequestInit = { method: "GET", signal, cache: "no-store",
    redirect: "error", credentials: "same-origin" };
  if (payload !== undefined) {
    init.method = "POST";
    init.headers = { "Content-Type": "application/json", "X-Arena-Request": "1" };
    init.body = JSON.stringify(payload);
  }
  const response = await fetcher(`/api/showmatch${path}`, init);
  let body: unknown = null;
  if (response.headers.get("content-type")?.includes("application/json"))
    body = await response.json();
  if (!response.ok) {
    let message = `叫抢请求未完成（${response.status}）`;
    if (response.status === 422 && path === "/games") message = ROLE_CREATE_ERROR;
    if (response.status === 404) message = "叫抢服务尚未启用";
    if (response.status === 409) message = "对局状态已变化，请核对服务";
    if (response.status === 503) message = "对局请求仍在收尾或服务暂不可用，请重试停止本场";
    if (response.status === 503 && body !== null && typeof body === "object"
      && "detail" in body && body.detail === "Showmatch spending unavailable")
      message = "付费模型暂不可用，请先核销解封或选择本地 Bot";
    const rejected = [403, 409, 422].includes(response.status)
      || (response.status === 503 && body !== null && typeof body === "object"
        && "detail" in body && body.detail === "Showmatch spending unavailable");
    throw new ShowmatchError(message, response.status, rejected);
  }
  if (body === null) throw new ShowmatchError("叫抢服务响应不是 JSON");
  return body;
}
function gamePath(game: string): string {
  if (!isGameId(game)) throw new ShowmatchError("无效对局标识");
  return `/games/${encodeURIComponent(game)}`;
}
export function createShowmatchApi(fetcher: typeof fetch = fetch): ShowmatchApi {
  return {
    status: async (signal) => decodeService(await request(fetcher, "/status", signal)),
    config: (signal) => createArenaApi(fetcher).status(signal),
    budget: (input, signal) => createArenaApi(fetcher).budget(input, signal),
    reconcile: (signal) => createArenaApi(fetcher).reconcile(signal),
    live: async (game, signal) => decodeLive(
      await request(fetcher, `${gamePath(game)}/live`, signal), game),
    create: async (input, signal) => {
      if (!validCreate(input)) throw new ShowmatchError("开局配置无效", 422, true);
      if (input.roles != null && !validRoles(input.roles))
        throw new ShowmatchError(ROLE_INPUT_HELP, 422, true);
      return decodeStatus(await request(fetcher, "/games", signal, input));
    },
    control: async (game, action, signal) => {
      if (!["pause", "resume", "stop"].includes(action))
        throw new ShowmatchError("控制动作无效", 422, true);
      return decodeStatus(await request(fetcher, `${gamePath(game)}/${action}`,
        signal, {}));
    },
  };
}
