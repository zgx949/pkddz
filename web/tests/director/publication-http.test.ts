import { createServer } from "node:http";
import { writeFileSync } from "node:fs";
import { describe, expect, it, vi } from "vitest";
import { createNetworkAdapter } from "../../src/director/session/adapter";
import { DirectorController } from "../../src/director/session/controller";
import { canPublish } from "../../src/director/session/publication";
import { deferred, sample, TestClock } from "./test-support";

describe("F1 controlled real HTTP pending/abort/late publication", () => {
  it("never repeats PUT when GET cannot establish the aborted request terminal state", async () => {
    const entered = deferred<void>();
    const release = deferred<void>();
    const committed = deferred<void>();
    let current = structuredClone(sample.timeline);
    let puts = 0;
    let pending = false;
    const audit: object[] = [];
    const server = createServer(async (req, res) => {
      res.setHeader("Content-Type", "application/json");
      if (req.method === "PUT") {
        let body = "";
        for await (const part of req) body += part;
        puts++;
        expect(JSON.parse(body)).toEqual(sample.document);
        pending = true; entered.resolve();
        await release.promise;
        current = structuredClone(sample.combined);
        pending = false; res.end('{"rev":2}'); committed.resolve();
        return;
      }
      const path = new URL(req.url!, "http://localhost").pathname;
      const value = path.endsWith("/tracks")
        ? [{ id: "a", name: "Controlled test", total: 1, finished: 1 }]
        : path === "/referee/games"
          ? [{ id: sample.timeline.game_id, status: "FINISHED" }]
          : path.endsWith("/events") ? sample.events : current;
      res.end(JSON.stringify(value));
    });
    await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
    const address = server.address();
    if (!address || typeof address === "string") throw new Error("No test port");
    const nativeFetch = globalThis.fetch;
    const fetcher: typeof fetch = async (input, init) => {
      if (init?.method !== "PUT") return nativeFetch(input, init);
      const abort = new AbortController();
      void entered.promise.then(() => abort.abort());
      return nativeFetch(input, { ...init, signal: abort.signal });
    };
    const socket = { readyState: 1, send: vi.fn(), close: vi.fn() };
    const adapter = createNetworkAdapter({
      origin: `http://127.0.0.1:${address.port}`, token: "controlled-test-only",
      fetch: fetcher, socket: () => socket as unknown as WebSocket,
    });
    const c = new DirectorController(new TestClock());
    const record = (phase: string) => {
      const s = c.snapshot();
      audit.push({ phase, puts, pending, serverRev: current.rev,
        clientRev: s.timeline?.rev, canPublish: canPublish(s),
        barrier: s.publicationBarrier?.phase, documentKnown: s.documentKnown });
    };
    try {
      await c.connect(adapter); await c.load(sample.timeline.game_id);
      sample.document.edits.forEach((edit) => c.add(edit));
      await c.save(); record("client-aborted-server-pending");
      expect(pending).toBe(true);
      await c.reload(); await c.save(); record("old-get-and-blocked-save");
      await c.load(sample.timeline.game_id); await c.save();
      c.disconnect(); await c.connect(adapter); await c.load(sample.timeline.game_id);
      await c.save(); record("same-game-load-and-reconnect-still-pending");
      expect(puts).toBe(1);
      release.resolve(); await committed.promise; record("server-late-commit");
      await c.reload(); c.restoreRecovery(); c.replaceEmpty(); await c.save();
      record("newer-get-import-not-termination");
      expect(current.rev).toBe(2);
      expect(c.snapshot().timeline?.rev).toBe(2);
      expect(c.snapshot().documentKnown).toBe(true);
      expect(c.snapshot().publicationBarrier?.phase).toBe("uncertain");
      expect(canPublish(c.snapshot())).toBe(false);
      expect(puts).toBe(1);
    } finally {
      release.resolve(); await committed.promise;
      c.dispose(); server.closeAllConnections();
      await new Promise<void>((resolve) => server.close(() => resolve()));
      if (process.env.T30_RECOVERY_EVIDENCE)
        writeFileSync(process.env.T30_RECOVERY_EVIDENCE, JSON.stringify({
          source: "Controlled native Node HTTP, not production assembly",
          eventHash: sample.hash, audit,
        }, null, 2));
    }
  });
});
