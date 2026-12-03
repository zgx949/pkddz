/** Transport tests exercise only in-memory fetch responses, never providers. */
import { describe, expect, it, vi } from "vitest";
import { createArenaApi } from "../../src/api/arena/api";
import { decodeLive, decodeStatus } from "../../src/arena/session/decode";
import { MIXED } from "../../src/arena/session/types";
import { json, live, status } from "./test-support";

describe("same-origin Arena boundary", () => {
  it("uses relative reads and guarded JSON writes", async () => {
    const fetcher = vi.fn<typeof fetch>(async () => json(status()));
    const api = createArenaApi(fetcher);
    const signal = new AbortController().signal;
    await api.status(signal);
    await api.create([...MIXED], signal);
    await api.control("safe-id_1", "pause", signal);
    expect(fetcher.mock.calls.map((call) => call[0])).toEqual([
      "/api/arena/status",
      "/api/arena/games",
      "/api/arena/games/safe-id_1/pause",
    ]);
    const write = fetcher.mock.calls[1]?.[1];
    expect(write).toMatchObject({
      method: "POST",
      body: JSON.stringify({ players: MIXED }),
      headers: { "Content-Type": "application/json", "X-Arena-Request": "1" },
      redirect: "error",
      cache: "no-store",
      signal,
    });
    expect(fetcher.mock.calls[2]?.[1]?.body).toBe("{}");
    expect(JSON.stringify(fetcher.mock.calls)).not.toMatch(
      /Bearer|Authorization|api_key/,
    );
  });
  it("reads a game and preserves unknown metering and the model", async () => {
    const value = live();
    const fetcher = vi.fn<typeof fetch>(async () => json(value));
    const result = await createArenaApi(fetcher).live(
      value.game_id,
      new AbortController().signal,
    );
    expect(fetcher.mock.calls[0]?.[0]).toBe(`/api/arena/games/${value.game_id}/live`);
    expect(result.cost_usd).toBeNull();
    expect(result.thinking_seat).toBe(0);
    expect(decodeStatus(status()).model_id).toBe("service-model-id");
  });
  it.each(["..", "../x", "x/y", "https://other", "x?token=secret", "x\n"])(
    "rejects unsafe resource identifiers without a request: %s",
    async (game) => {
      const fetcher = vi.fn();
      const api = createArenaApi(fetcher);
      await expect(api.live(game, new AbortController().signal)).rejects.toThrow(
        "标识无效",
      );
      expect(fetcher).not.toHaveBeenCalled();
    },
  );
  it.each([
    [404, "尚未启用"],
    [409, "已变化"],
    [503, "暂不可用"],
    [500, "500"],
  ])("classifies HTTP %i honestly", async (code, text) => {
    const api = createArenaApi(
      vi.fn(async () => json({ detail: "private" }, Number(code))),
    );
    await expect(api.status(new AbortController().signal)).rejects.toThrow(
      String(text),
    );
  });
  it("rejects non-JSON, malformed data and mismatched games", async () => {
    const api = createArenaApi(vi.fn(async () => new Response("<html>offline</html>")));
    await expect(api.status(new AbortController().signal)).rejects.toThrow("不是 JSON");
    expect(() => decodeStatus({ ...status(), cost_usd: "NaN" })).toThrow();
    expect(() => decodeLive(live(), "another")).toThrow();
    expect(() => decodeLive({ ...live(), thinking_seat: 3 }, live().game_id)).toThrow();
    expect(() => decodeLive({ ...live(), state: {} }, live().game_id)).toThrow();
    expect(() => decodeStatus({ ...status(), calls: -1 })).toThrow();
  });
  it("honors cancellation and distinguishes unavailable service", async () => {
    const pending = new AbortController();
    pending.abort();
    const api = createArenaApi(
      vi.fn(async () => {
        throw new Error("network");
      }),
    );
    await expect(api.status(pending.signal)).rejects.toMatchObject({
      name: "AbortError",
    });
    await expect(api.status(new AbortController().signal)).rejects.toThrow("无法连接");
    expect(decodeStatus(status({ enabled: false })).enabled).toBe(false);
  });
  it("preserves canonical Decimal strings including small scientific costs", () => {
    expect(decodeStatus(status({ cost_usd: "3E-7" })).cost_usd).toBe("3E-7");
    expect(decodeStatus(status({ reserved_usd: "0E-8" })).reserved_usd).toBe("0E-8");
    expect(() => decodeStatus(status({ cost_usd: "Infinity" }))).toThrow();
  });
});
