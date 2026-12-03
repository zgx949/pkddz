/** Ordinary inputs and browser storage exercise the shared next-game editor. */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useState } from "react";
import { RoleSettings, useRolePlan } from "../../src/controls/settings/RoleSettings";
import { ROLE_STORAGE_KEY, defaultRoles, readPlan, validRoles } from "../../src/controls/settings/role-plan";
import { createArenaApi } from "../../src/api/arena/api";
import { status } from "./test-support";
import type { Players } from "../../src/arena/session/types";
function Editor() {
  const [players, change] = useState<Players>(["greedy_bot", "random_bot", "greedy_bot"]);
  const plan = useRolePlan(players, change);
  return <><RoleSettings plan={plan} /><output>{JSON.stringify({ players, roles: plan.roles })}</output></>;
}
beforeEach(() => {
  const data = new Map<string, string>();
  vi.stubGlobal("localStorage", { getItem: (key: string) => data.get(key) ?? null,
    setItem: (key: string, value: string) => data.set(key, value),
    clear: () => data.clear() });
  window.localStorage.clear(); vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("offline"))); });
afterEach(() => { cleanup(); window.localStorage.clear(); vi.unstubAllGlobals(); });
describe("physical role editor", () => {
  it("saves and restores custom names, styles and independent voices after refresh", async () => {
    const mounted = render(<Editor />);
    fireEvent.change(screen.getByLabelText("物理席 A昵称"), { target: { value: "武侠掌柜" } });
    fireEvent.change(screen.getByLabelText("物理席 A人设"), { target: { value: "custom" } });
    expect((screen.getByRole("button", { name: "保存本机方案" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("物理席 A自定义人设"), { target: { value: "温柔幽默，说话简短" } });
    fireEvent.change(screen.getByLabelText("物理席 A音色"), { target: { value: "sichuan" } });
    fireEvent.change(screen.getByLabelText("物理席 C音色"), { target: { value: "playful" } });
    fireEvent.click(screen.getByRole("button", { name: "保存本机方案" }));
    expect(readPlan()?.roles[0]).toMatchObject({ display_name: "武侠掌柜", persona_id: "custom", voice_profile: "sichuan" });
    fireEvent.change(screen.getByLabelText("物理席 A昵称"), { target: { value: "临时改动" } });
    fireEvent.click(screen.getByRole("button", { name: "恢复已保存方案" }));
    expect((screen.getByLabelText("物理席 A昵称") as HTMLInputElement).value).toBe("武侠掌柜");
    mounted.unmount(); render(<Editor />);
    await waitFor(() => expect((screen.getByLabelText("物理席 A昵称") as HTMLInputElement).value).toBe("武侠掌柜"));
    expect((screen.getByLabelText("物理席 C音色") as HTMLSelectElement).value).toBe("playful");
    expect(screen.getByText(/不追改当前局/)).toBeTruthy();
  });
  it("rejects malformed browser plans and quoted pseudo HTML while allowing plain quoted names", () => {
    window.localStorage.setItem(ROLE_STORAGE_KEY, '{"roles":"untrusted"}');
    expect(readPlan()).toBeNull();
    const roles = defaultRoles();
    roles[0].display_name = '<img src=x>';
    expect(validRoles(roles)).toBe(false);
    roles[0].display_name = '掌柜"甲';
    expect(validRoles(roles)).toBe(true);
  });
  it("posts roles only when explicitly supplied and never rewrites the caller's choices", async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify(status()), { headers: { "Content-Type": "application/json" } }));
    const roles = defaultRoles(); roles[0].voice_profile = "tvb";
    await createArenaApi(fetcher).create(["greedy_bot", "greedy_bot", "random_bot"], new AbortController().signal, roles);
    expect(JSON.parse(fetcher.mock.calls[0]![1].body)).toMatchObject({ roles });
    expect(roles[0].voice_profile).toBe("tvb");
  });
});
