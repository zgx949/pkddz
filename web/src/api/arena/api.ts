import type { ArenaCreate, ShowmatchRoles } from "../../shared/types";
import { ROLE_CREATE_ERROR, ROLE_INPUT_HELP, validRoles } from "../../controls/settings/role-plan";
/** Same-origin Arena transport: no addresses, keys, SDKs or automatic writes. */
import { ArenaError, decodeLive, decodeStatus, isPlayers } from "../../arena/session/decode";
import type { ArenaApi, Players } from "../../arena/session/types";
import { SPENDING_BLOCKED } from "../../arena/session/types";
import { isGameId } from "../../arena/session/game-id";

const ROOT = "/api/arena";
async function responseBody(response: Response): Promise<unknown> {
  if (!response.headers.get("content-type")?.toLowerCase().includes("application/json"))
    throw new ArenaError("服务响应不是 JSON，请检查对局服务");
  try {
    return await response.json();
  } catch {
    throw new ArenaError("无法读取对局服务响应");
  }
}
async function creationRejected(response: Response): Promise<boolean> {
  const media = response.headers.get("content-type")?.split(";")[0]?.trim();
  if (media?.toLowerCase() !== "application/json") return false;
  try {
    const data: unknown = await response.json();
    return (
      data !== null &&
      typeof data === "object" &&
      !Array.isArray(data) &&
      Object.keys(data).length === 1 &&
      "detail" in data &&
      data.detail === "Arena spending unavailable"
    );
  } catch {
    return false;
  }
}
async function httpError(response: Response, creating: boolean): Promise<never> {
  if (creating && response.status === 503 && (await creationRejected(response)))
    throw new ArenaError(`${SPENDING_BLOCKED}；可选择本地 Bot，或停止本局后保守核销解封`,
      503, "rejected");
  if (response.status === 404) throw new ArenaError("对局服务尚未启用", 404);
  if (response.status === 409)
    throw new ArenaError("对局状态已变化，正在重新核对", 409);
  if (response.status === 503) throw new ArenaError("对局服务暂不可用", 503);
  if (creating && response.status === 422)
    throw new ArenaError(ROLE_CREATE_ERROR, 422, "rejected");
  if (response.status === 422)
    throw new ArenaError("预算或请求无效，请检查金额范围、总上限及已支出预留", 422);
  throw new ArenaError(`对局请求未完成（${response.status}）`, response.status);
}
async function request(
  fetcher: typeof fetch,
  path: string,
  signal: AbortSignal,
  payload?: object,
): Promise<unknown> {
  const init: RequestInit = {
    signal,
    cache: "no-store",
    redirect: "error",
    credentials: "same-origin",
    method: "GET",
  };
  if (payload !== undefined) {
    init.method = "POST";
    init.headers = { "Content-Type": "application/json", "X-Arena-Request": "1" };
    init.body = JSON.stringify(payload);
  }
  let response: Response;
  try {
    response = await fetcher(`${ROOT}${path}`, init);
  } catch {
    if (signal.aborted) throw new DOMException("Aborted", "AbortError");
    throw new ArenaError("无法连接对局服务，正在重试连接");
  }
  if (!response.ok) await httpError(response, path === "/games" && !!payload);
  return responseBody(response);
}
function gamePath(game: string) {
  if (!isGameId(game)) throw new ArenaError("对局标识无效");
  return `/games/${encodeURIComponent(game)}`;
}
/** Inject fetch only in tests; every constructed path is relative and fixed. */
export function createArenaApi(
  fetcher: typeof fetch = (...args) => fetch(...args),
): ArenaApi {
  async function create(players: Players, signal: AbortSignal, roles?: ShowmatchRoles) {
    if (!isPlayers(players)) throw new ArenaError("请选择三席选手", 422, "rejected");
    if (roles !== undefined && !validRoles(roles)) throw new ArenaError(ROLE_INPUT_HELP, 422, "rejected");
    const input: ArenaCreate = { players };
    if (roles !== undefined) input.roles = roles;
    return decodeStatus(await request(fetcher, "/games", signal, input));
  }
  return {
    status: async (signal) => decodeStatus(await request(fetcher, "/status", signal)),
    live: async (game, signal) =>
      decodeLive(await request(fetcher, `${gamePath(game)}/live`, signal), game),
    create,
    reconcile: async (signal) =>
      decodeStatus(await request(fetcher, "/reconcile", signal, {})),
    budget: async (input, signal) =>
      decodeStatus(await request(fetcher, "/budget", signal, input)),
    control: async (game, action, signal) =>
      decodeStatus(await request(fetcher, `${gamePath(game)}/${action}`, signal, {})),
  };
}
