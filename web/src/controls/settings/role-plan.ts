/** Browser preferences are next-game input; game identity always comes from live. */
import Ajv2020 from "ajv/dist/2020.js";
import schema from "../../shared/contracts.schema.json";
import { roleOptions } from "../../shared/contract-samples";
import type { ShowmatchRoles, ShowmatchRoleOptions } from "../../shared/types";
import { isPlayers } from "../../arena/session/decode";
import type { Players } from "../../arena/session/types";

export type Roles = ShowmatchRoles;
export const ROLE_STORAGE_KEY = "pkddz-seat-plan/v1";
export const ROLE_INPUT_HELP = "昵称需为 1–16 字，自定义人设需为 1–240 字；不能只含空白，也不能含换行、Tab、控制字符或 < > `。";
export const ROLE_CREATE_ERROR = "角色或开局参数无效，请检查昵称、人设文字和单局设置后重试";
const ajv = new Ajv2020({ strict: false, ownProperties: true });
ajv.addSchema(schema, "role-plan");
const shape = ajv.compile<Roles>({ type: "array", minItems: 3, maxItems: 3,
  items: { $ref: "role-plan#/$defs/ShowmatchSeatRole" } });
const optionsShape = ajv.compile<ShowmatchRoleOptions>({
  $ref: "role-plan#/$defs/ShowmatchRoleOptions" });
const visible = (text: string) => !/[\p{C}<>`]/u.test(text);
export function validRoles(value: unknown): value is Roles {
  return shape(value) && value.every((role) => {
    // Match the server: reject controls and enforce length on raw text first.
    const style = role.custom_style ?? "";
    return visible(role.display_name) && !!role.display_name.trim()
      && Array.from(role.display_name).length <= roleOptions.max_name_length
      && visible(style) && Array.from(style).length <= roleOptions.max_style_length
      && (role.persona_id === "custom") === !!style.trim();
  });
}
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
