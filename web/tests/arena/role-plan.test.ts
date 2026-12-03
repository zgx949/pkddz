/** Raw role text must match the unchanged server validation before any trimming. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { defaultRoles, readPlan, validRoles, ROLE_STORAGE_KEY } from "../../src/controls/settings/role-plan";
import type { Roles } from "../../src/controls/settings/role-plan";
const controls = ["\n", "\r", "\t", "\u0000", "\u0085", "\u200d"];
const placements = controls.flatMap((character) => [character + "文字", "文" + character + "字", "文字" + character]);
function custom(): Roles {
  const roles = defaultRoles();
  roles[0] = { ...roles[0], persona_id: "custom", custom_style: "温柔幽默，说话简短" };
  return roles;
}
beforeEach(() => {
  const storage = new Map<string, string>();
  vi.stubGlobal("localStorage", { getItem: (key: string) => storage.get(key) ?? null,
    setItem: (key: string, value: string) => storage.set(key, value) });
});
afterEach(() => vi.unstubAllGlobals());
describe("raw role boundary", () => {
  it.each(placements)("rejects name controls before normalization: %j", (value) => {
    const roles = custom(); roles[0].display_name = value;
    expect(validRoles(roles)).toBe(false);
  });
  it.each(placements)("rejects style controls before normalization: %j", (value) => {
    const roles = custom(); roles[0].custom_style = value;
    expect(validRoles(roles)).toBe(false);
  });
  it.each(["", " ", "\u00a0\u3000"])("rejects blank custom text and names: %j", (value) => {
    const roles = custom(); roles[0].custom_style = value;
    expect(validRoles(roles)).toBe(false);
    roles[0].custom_style = "简短"; roles[0].display_name = value;
    expect(validRoles(roles)).toBe(false);
  });
  it("counts raw Unicode code points and whitespace before the server trims", () => {
    const roles = custom(); roles[0].display_name = "😀".repeat(16);
    roles[0].custom_style = "😀".repeat(240);
    expect(validRoles(roles)).toBe(true);
    roles[0].display_name += " "; expect(validRoles(roles)).toBe(false);
    roles[0].display_name = " 掌柜 "; roles[0].custom_style += " ";
    expect(validRoles(roles)).toBe(false);
    roles[0].custom_style = " 温柔幽默 "; expect(validRoles(roles)).toBe(true);
  });
  it("preserves server preset/custom semantics without hiding controls", () => {
    const roles = custom(); roles[0].persona_id = "neutral";
    expect(validRoles(roles)).toBe(false);
    roles[0].custom_style = " \u3000"; expect(validRoles(roles)).toBe(true);
    roles[0].custom_style = "\n"; expect(validRoles(roles)).toBe(false);
    roles[0].custom_style = ""; expect(validRoles(roles)).toBe(true);
  });
  it("discards a previously saved trailing-control plan instead of silently rewriting it", () => {
    const roles = custom(); roles[0].custom_style += "\n";
    const raw = JSON.stringify({ format: ROLE_STORAGE_KEY, players: ["greedy_bot", "greedy_bot", "random_bot"], roles });
    window.localStorage.setItem(ROLE_STORAGE_KEY, raw);
    expect(readPlan()).toBeNull();
    expect(window.localStorage.getItem(ROLE_STORAGE_KEY)).toBe(raw);
    roles[0].custom_style = " 温柔幽默 ";
    window.localStorage.setItem(ROLE_STORAGE_KEY, JSON.stringify({ format: ROLE_STORAGE_KEY,
      players: ["greedy_bot", "greedy_bot", "random_bot"], roles }));
    expect(readPlan()?.roles[0].custom_style).toBe(" 温柔幽默 ");
  });
});
