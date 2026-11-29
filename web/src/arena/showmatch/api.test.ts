import { expect, it, vi } from "vitest";
import { createShowmatchApi } from "./api";
import { decodeLive, decodeService, decodeStatus } from "./decode";
import { json, live, receipt } from "./test-support";
it("uses only S2 paths and the existing same-origin write header", async () => {
  const fetcher = vi.fn<typeof fetch>(async () => json(receipt()));
  const api = createShowmatchApi(fetcher);
  const signal = new AbortController().signal;
  await api.create({ mode_id: "happy-call-rob/v1", players: [
    "greedy_bot", "random_bot", "greedy_bot",
  ] }, signal);
  await api.control("showmatch-test", "pause", signal);
  expect(fetcher.mock.calls[0]).toEqual(["/api/showmatch/games",
    expect.objectContaining({
    method: "POST", redirect: "error", credentials: "same-origin", cache: "no-store",
    headers: { "Content-Type": "application/json", "X-Arena-Request": "1" },
  })]);
  expect(fetcher.mock.calls[1]?.[0]).toBe("/api/showmatch/games/showmatch-test/pause");
});
it("keeps service and control envelopes distinct", () => {
  expect(decodeService({ enabled: true, active: null }).active).toBeNull();
  expect(() => decodeStatus({ ...receipt(), active: null })).toThrow();
  expect(() => decodeService(receipt())).toThrow();
  const status = receipt({ cursor: null, status: "error" });
  expect(decodeStatus(status).cursor).toBeNull();
  Reflect.deleteProperty(status, "cursor");
  expect(() => decodeStatus(status)).toThrow();
});
it.each(["game", "extra", "unsafe", "roster", "mapping", "rank",
  "journal-future", "engine-future"])(
  "rejects live damage %s", (damage) => {
    const value = live();
    if (damage === "game") value.game_id = "other";
    if (damage === "extra") Object.assign(value, { Header: {} });
    if (damage === "unsafe") value.calls = Number.MAX_SAFE_INTEGER + 1;
    if (damage === "roster") value.roster.reverse();
    if (damage === "mapping") value.engine_to_physical = [0, 0, 1];
    if (damage === "rank") value.bid_view!.hands[0] = "illegal";
    if (damage === "journal-future") value.cursor!.journal_seq = 0;
    if (damage === "engine-future") value.cursor!.engine_seq = 0;
    expect(() => decodeLive(value, live().game_id)).toThrow();
  });
it.each(["../archive", "abc?token=x", "a/b", "a#secret"])(
  "rejects resource syntax before IO: %s", async (game) => {
    const fetcher = vi.fn();
    await expect(createShowmatchApi(fetcher).live(game, new AbortController().signal))
      .rejects.toThrow();
    expect(fetcher).not.toHaveBeenCalled();
  });
it.each([404, 409, 503])("reports HTTP %s without fallback", async (code) => {
  const fetcher = vi.fn(async () => json({ detail: "unavailable" }, code));
  const api = createShowmatchApi(fetcher);
  await expect(api.status(new AbortController().signal))
    .rejects.toMatchObject({ code });
  expect(fetcher).toHaveBeenCalledTimes(1);
});
