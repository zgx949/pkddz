import { describe, expect, it, vi } from "vitest";
import { createNetworkAdapter } from "../../src/director/session/adapter";
import { decodeAgentLogs } from "../../src/audit/agent-logs/agent-logs";
import { log, page } from "./agent-log-test-support";

describe("private monitoring transport", () => {
  it("uses existing referee Bearer GET, encoded game, filters, cursor and abort signal", async () => {
    const fetcher = vi.fn(async () => new Response(JSON.stringify(page([log()]))));
    const adapter = createNetworkAdapter({ token: "local-referee", origin: "http://127.0.0.1:5187", fetch: fetcher });
    const signal = new AbortController().signal;
    await adapter.agentLogs!("g a", { seat: "0", phase: "bid", onlyErrors: true }, 0, signal);
    const [url, init] = fetcher.mock.calls[0] as unknown as [URL, RequestInit];
    expect(url.pathname).toBe("/referee/games/g%20a/llm-calls");
    expect(url.searchParams.get("seat")).toBe("0");
    expect(url.searchParams.get("phase")).toBe("bid");
    expect(url.searchParams.get("only_errors")).toBe("true");
    expect(init).toMatchObject({ method: "GET", signal, cache: "no-store", headers: { Authorization: "Bearer local-referee" } });
  });
  it.each([null, {}, { items: [], next_after_id: -1, has_more: false },
    { ...page([log()]), next_after_id: 0 },
    { items: [], next_after_id: 0, has_more: true },
    { ...page([log()]), items: [{ ...log(), request: null }] },
    { ...page([log()]), items: [{ ...log(), latency_ms: { bad: true } }] },
    { ...page([log()]), items: [{ ...log(), cost_usd: -1 }] },
  ])("rejects malformed or non-advancing payloads", (value) => {
    expect(() => decodeAgentLogs(value, 0)).toThrow();
  });
});
