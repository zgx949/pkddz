/** Both create transports enforce the raw role boundary without making a POST. */
import { expect, it, vi } from "vitest";
import { createArenaApi } from "../../src/api/arena/api";
import { createShowmatchApi } from "../../src/api/showmatch/api";
import { defaultRoles } from "../../src/controls/settings/role-plan";
import { MIXED } from "../../src/arena/session/types";
it.each(["\n文字", "文字\n", "文\r字", "文\t字"])("blocks raw custom text %j in both transports", async (text) => {
  const roles = defaultRoles(); roles[0] = { ...roles[0], persona_id: "custom", custom_style: text };
  const fetcher = vi.fn<typeof fetch>(); const signal = new AbortController().signal;
  await expect(createArenaApi(fetcher).create([...MIXED], signal, roles))
    .rejects.toMatchObject({ code: 422, outcome: "rejected" });
  await expect(createShowmatchApi(fetcher).create({ mode_id: "happy-call-rob/v1", players: [...MIXED], roles }, signal))
    .rejects.toMatchObject({ code: 422, rejected: true });
  expect(fetcher).not.toHaveBeenCalled();
});
