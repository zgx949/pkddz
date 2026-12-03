import { createServer } from "node:http";
import { writeFileSync } from "node:fs";
import { describe, expect, it, vi } from "vitest";
import { createNetworkAdapter } from "../../src/director/session/adapter";
import { candidate, envelope } from "./candidate-test-support";
import { DirectorController } from "../../src/director/session/controller";
import { canPublish } from "../../src/director/session/publication";
import { deferred, sample, TestClock } from "./test-support";

describe("candidate retention over controlled native HTTP", () => {
  it("keeps old-base seven and original six after actual abort, late commit and GET3", async () => {
    const entered = deferred<void>(), release = deferred<void>(), committed = deferred<void>();
    let current = structuredClone(sample.timeline), puts = 0, pending = false;
    const trace: object[] = [];
    const server = createServer(async (req, res) => {
      res.setHeader("Content-Type", "application/json");
      res.setHeader("Cache-Control", "no-store");
      if (req.method === "PUT") {
        let body = ""; for await (const part of req) body += part;
        puts++; expect(JSON.parse(body)).toEqual(sample.document);
        pending = true; entered.resolve(); await release.promise;
        current = structuredClone(sample.combined); pending = false;
        res.end('{"rev":2}'); committed.resolve(); return;
      }
      const path = new URL(req.url!, "http://localhost").pathname;
      const value = path.endsWith("/tracks")
        ? [{ id: "a", name: "Controlled candidate test", total: 1, finished: 1 }]
        : path === "/referee/games"
          ? [{ id: sample.timeline.game_id, status: "FINISHED" }]
          : path.endsWith("/events") ? sample.events : current;
      res.end(JSON.stringify(value));
    });
    await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
    const address = server.address();
    if (!address || typeof address === "string") throw new Error("Missing test port");
    const nativeFetch = globalThis.fetch;
    const fetcher: typeof fetch = async (input, init) => {
      if (init?.method !== "PUT") return nativeFetch(input, init);
      const abort = new AbortController();
      void entered.promise.then(() => abort.abort());
      return nativeFetch(input, { ...init, signal: abort.signal });
    };
    const socket = { readyState: 1, send: vi.fn(), close: vi.fn() };
    const adapter = createNetworkAdapter({
      origin: `http://127.0.0.1:${address.port}`, token: "candidate-controlled-only",
      fetch: fetcher, socket: () => socket as unknown as WebSocket,
    });
    const c = new DirectorController(new TestClock());
    const mark = (phase: string) => {
      const s = c.snapshot();
      trace.push({ phase, puts, pending, serverRev: current.rev,
        clientRev: s.timeline?.rev, canPublish: canPublish(s),
        barrier: s.publicationBarrier?.phase, dirty: s.dirty,
        documentKnown: s.documentKnown, draft: s.draft,
        retainedCandidate: s.retainedCandidate, original: s.recoveryFile });
    };
    try {
      await c.connect(adapter); await c.load(sample.timeline.game_id);
      sample.document.edits.forEach((edit) => c.add(edit));
      await c.save(); mark("client abort while server publication remains pending");
      expect(pending).toBe(true);
      await c.reload(); await c.save(); expect(puts).toBe(1);
      release.resolve(); await committed.promise; await c.reload();
      c.importFile(JSON.stringify(candidate)); mark("explicit seven-edit candidate at base2");
      current = envelope(3);
      expect({ ...current, rev: 2 }).toEqual(sample.combined);
      await c.reload(); mark("GET3 only changes publication envelope, candidate remains base2");
      expect(c.snapshot().retainedCandidate).toEqual(candidate);
      expect(c.snapshot().draft).toEqual({ base_rev: 3, edits: [] });
      c.disconnect(); await c.connect(adapter); await c.load(sample.timeline.game_id);
      c.restoreRecovery(); expect(c.snapshot().draft?.edits).toHaveLength(6);
      expect(c.snapshot().retainedCandidate).toEqual(candidate);
      c.restoreCandidate(); await c.save();
      mark("explicit current-base loading preserves old-base backup and unknown lock");
      expect(c.snapshot().draft).toEqual({ ...candidate, base_rev: 3 });
      expect(c.snapshot().recoveryFile).toEqual(sample.document);
      expect(canPublish(c.snapshot())).toBe(false); expect(puts).toBe(1);
    } finally {
      release.resolve(); if (puts) await committed.promise;
      c.dispose(); server.closeAllConnections();
      await new Promise<void>((resolve) => server.close(() => resolve()));
      if (process.env.T30_CANDIDATE_HTTP_EVIDENCE)
        writeFileSync(process.env.T30_CANDIDATE_HTTP_EVIDENCE, JSON.stringify({
          source: "Controlled native HTTP; rev3 is a T24 publication envelope over public base1-apply rev2 contents, not production IO or apply(base2)",
          eventHash: sample.hash, puts, closed: true, trace,
        }, null, 2));
    }
  });
});
