import { expect, it, vi } from "vitest";
import { createShowmatchApi } from "../../src/api/showmatch/api";
import { decodeLive, decodeService, decodeStatus } from "../../src/showmatch/session/decode";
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
it.each(["name", "provider", "revision"])(
  "cross-binds the nested roster: %s", (damage) => {
    const incoming = live();
    if (damage === "provider") incoming.timeline!.roster[0].provider = "random_bot";
    else incoming.timeline!.roster[0].display_name = "CHANGED";
    if (damage === "revision") {
      incoming.timeline!.rev!++;
      incoming.cursor!.journal_seq++;
    }
    expect(() => decodeLive(incoming, incoming.game_id)).toThrow();
  });
it.each(["other-landlord", "same-landlord", "top-landlord", "historical-lock"])(
  "cross-binds physical landlord and play mapping: %s", (damage) => {
    const incoming = live();
    const play = incoming.timeline!.segments[1];
    if (play?.kind !== "play") throw new Error("Missing play");
    if (damage === "other-landlord") play.engine_to_physical = [0, 1, 2];
    if (damage === "same-landlord") play.engine_to_physical = [1, 0, 2];
    if (damage === "top-landlord") incoming.landlord_physical_seat = 2;
    if (damage === "historical-lock") {
      const bid = incoming.timeline!.segments[0];
      if (bid.kind !== "bid") throw new Error("Missing bid");
      const lock = bid.clips.find((clip) => clip.track === "bid.overlay"
        && clip.payload.landlord_physical_seat !== null)!;
      if (lock.track === "bid.overlay") lock.payload.landlord_physical_seat = 2;
    }
    expect(() => decodeLive(incoming, incoming.game_id)).toThrow();
  });
