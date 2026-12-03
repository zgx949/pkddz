/** Browser preferences are next-game input; game identity always comes from live. */
import { roleOptions } from "../../shared/contract-samples";
import type { ShowmatchRoleOptions } from "../../shared/types";
import { isPlayers } from "../../arena/session/decode";
import type { Players } from "../../arena/session/types";

import { optionsShape, validRoles, type Roles } from "../../arena/session/types";
export { ROLE_CREATE_ERROR, ROLE_INPUT_HELP, validRoles, type Roles } from "../../arena/session/types";

export const ROLE_STORAGE_KEY = "pkddz-seat-plan/v1";
export function defaultRoles(): Roles {
  return structuredClone(roleOptions.defaults);
}
export function readPlan(): { players: Players; roles: Roles } | null {
  try {
    const raw: unknown = JSON.parse(window.localStorage.getItem(ROLE_STORAGE_KEY) ?? "null");
    if (!raw || typeof raw !== "object" || !("format" in raw)
      || raw.format !== ROLE_STORAGE_KEY || !("players" in raw) || !("roles" in raw)
      || !isPlayers(raw.players) || !validRoles(raw.roles)) return null;
    return { players: [...raw.players], roles: structuredClone(raw.roles) };
  } catch { return null; }
}
export async function readRoleOptions(signal: AbortSignal): Promise<ShowmatchRoleOptions> {
  const response = await fetch("/api/arena/role-options", { signal, cache: "no-store",
    credentials: "same-origin", redirect: "error" });
  const body: unknown = await response.json();
  if (!response.ok || !optionsShape(body)) throw new Error("角色选项暂不可用");
  return body;
}
export { roleOptions };
