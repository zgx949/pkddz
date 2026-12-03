/** Only the narrow, pre-admission Arena rejection confirms no game was created. */
import { describe, expect, it, vi } from "vitest";
import { createArenaApi } from "../../src/api/arena/api";
import { ArenaError } from "../../src/arena/session/decode";
import { json } from "./test-support";
import { MIXED } from "../../src/arena/session/types";

const refusal = { detail: "Arena spending unavailable" };
const signal = () => new AbortController().signal;
function response(body: string, media: string, code = 503): Response {
  return new Response(body, { status: code, headers: { "Content-Type": media } });
}
describe("create response outcome", () => {
  it("defaults unqualified status errors to unknown", () => {
    expect(new ArenaError("对局服务暂不可用", 503).outcome).toBe("unknown");
  });
  it.each(["application/json", "Application/JSON; charset=utf-8"])(
    "recognizes the complete fixed rejection with media %s",
    async (media) => {
      const fetcher = vi.fn<typeof fetch>(async () =>
        response(JSON.stringify(refusal), media),
      );
      await expect(createArenaApi(fetcher).create([...MIXED], signal()))
        .rejects.toMatchObject({ code: 503, outcome: "rejected" });
      expect(fetcher).toHaveBeenCalledTimes(1);
    },
  );
  it.each([
    ["application/json", '{"detail":"Resource unavailable"}', 503],
    ["application/json", JSON.stringify(refusal), 500],
    ["text/html", JSON.stringify(refusal), 503],
    ["x-application/json", JSON.stringify(refusal), 503],
    ["application/json-invalid", JSON.stringify(refusal), 503],
    ["application/json, text/html", JSON.stringify(refusal), 503],
    ["application/json", '{"detail":', 503],
    ["application/json", "null", 503],
    ["application/json", JSON.stringify([refusal]), 503],
    ["application/json", '{"detail":503}', 503],
    ["application/json", JSON.stringify({ ...refusal, uncertain: true }), 503],
    ["application/json", "{}", 201],
    ["text/html", "<html>unavailable</html>", 201],
  ])("keeps ambiguous response %s / %s / %i unknown", async (media, body, code) => {
    const fetcher = vi.fn<typeof fetch>(async () => response(body, media, code));
    await expect(createArenaApi(fetcher).create([...MIXED], signal()))
      .rejects.toMatchObject({ outcome: "unknown" });
    expect(fetcher).toHaveBeenCalledTimes(1);
  });
  it("keeps interrupted bodies and disconnected transports unknown", async () => {
    const fetcher = vi.fn<typeof fetch>(async () => {
      throw new TypeError("connection lost");
    });
    await expect(createArenaApi(fetcher).create([...MIXED], signal()))
      .rejects.toMatchObject({ outcome: "unknown" });
    fetcher.mockResolvedValue(new Response(new ReadableStream({
      start(controller) { controller.error(new TypeError("incomplete body")); },
    }), { status: 503, headers: { "Content-Type": "application/json" } }));
    await expect(createArenaApi(fetcher).create([...MIXED], signal()))
      .rejects.toMatchObject({ outcome: "unknown" });
  });
  it("never treats status or controls as rejected creation", async () => {
    const api = createArenaApi(vi.fn(async () => json(refusal, 503)));
    await expect(api.status(signal())).rejects.toMatchObject({ outcome: "unknown" });
    await expect(api.control("old-game", "stop", signal()))
      .rejects.toMatchObject({ outcome: "unknown" });
  });
});

it.each(["application/json", "text/plain"])("keeps a create HTTP 422 with %s correctable without blaming the budget", async (media) => {
  const fetcher = vi.fn<typeof fetch>(async () => response('{"detail":"Invalid request"}', media, 422));
  await expect(createArenaApi(fetcher).create([...MIXED], signal())).rejects.toMatchObject({
    code: 422, outcome: "rejected", message: expect.stringContaining("角色或开局参数"),
  });
  expect(fetcher).toHaveBeenCalledTimes(1);
});
it("preserves non-create 422 budget/control semantics", async () => {
  const api = createArenaApi(vi.fn(async () => json({ detail: "Invalid request" }, 422)));
  await expect(api.budget({ game_cap_usd: "0" }, signal())).rejects.toMatchObject({
    code: 422, outcome: "unknown", message: expect.stringContaining("预算"),
  });
  await expect(api.control("old-game", "pause", signal())).rejects.toMatchObject({ outcome: "unknown" });
});
