import { describe, expect, it, vi } from "vitest";
import type { OverrideFile } from "../../src/shared/types";
import { createNetworkAdapter } from "../../src/director/session/adapter";
import { DirectorController } from "../../src/director/session/controller";
import { DirectorError } from "../../src/director/editor/contracts";
import { sample, TestAdapter, TestClock } from "./test-support";

function network(put: () => Promise<Response>) {
  let puts = 0;
  let current = structuredClone(sample.timeline);
  const fetcher = vi.fn(
    async (input: URL | RequestInfo, init?: RequestInit) => {
      if (init?.method === "PUT") {
        puts++;
        return put();
      }
      const path = new URL(String(input)).pathname;
      const value = path.endsWith("/tracks")
        ? [{ id: "t30", name: "Test", total: 1, finished: 1 }]
        : path === "/referee/games"
          ? [{ id: sample.timeline.game_id, status: "FINISHED" }]
          : path.endsWith("/events")
            ? sample.events
            : current;
      return new Response(JSON.stringify(value));
    },
  );
  const socket = {
    readyState: 1,
    send: vi.fn(),
    close: vi.fn(),
  } as unknown as WebSocket;
  const adapter = createNetworkAdapter({
    origin: "http://localhost:1",
    token: "throwaway-test",
    fetch: fetcher as typeof fetch,
    socket: () => socket,
  });
  return {
    adapter,
    puts: () => puts,
    current: (timeline: typeof current) => {
      current = timeline;
    },
  };
}
async function load(
  adapter: TestAdapter | ReturnType<typeof network>["adapter"],
) {
  const controller = new DirectorController(new TestClock());
  await controller.connect(adapter);
  await controller.load(sample.timeline.game_id);
  controller.add(sample.document.edits[0]!);
  return controller;
}
describe("F1 publication outcome recovery", () => {
  it("invokes fetch without rebinding the native receiver", async () => {
    let receiver: unknown = "not called";
    const fetcher: typeof fetch = async function (this: unknown) {
      receiver = this;
      if (this !== undefined) throw new Error("Illegal receiver");
      return new Response("[]");
    };
    const adapter = createNetworkAdapter({
      origin: "http://localhost:1",
      token: "throwaway-test",
      fetch: fetcher,
    });
    await expect(adapter.tracks(new AbortController().signal)).resolves.toEqual(
      [],
    );
    expect(receiver).toBeUndefined();
  });
  it.each([
    "q021",
    "stream",
    "missing-rev",
    "wrong-rev",
    "fetch",
    "unknown-503",
    "ambiguous-503",
    "extra-ack",
  ])(
    "locks %s outcomes and retains the complete document without a second PUT",
    async (kind) => {
      const stub = network(async () => {
        if (kind === "fetch") throw new Error("secret URL");
        if (kind === "stream")
          return {
            ok: true,
            json: async () => {
              throw new Error("secret body");
            },
          } as unknown as Response;
        if (kind === "q021")
          return new Response(
            '{"detail":"Override publication outcome uncertain"}',
            { status: 503 },
          );
        if (kind === "unknown-503")
          return new Response("invalid response", { status: 503 });
        if (kind === "ambiguous-503")
          return new Response(
            '{"detail":"Resource unavailable","extra":true}',
            { status: 503 },
          );
        if (kind === "extra-ack")
          return new Response('{"rev":2,"unexpected":true}');
        return new Response(
          JSON.stringify(kind === "wrong-rev" ? { rev: 99 } : {}),
        );
      });
      const controller = await load(stub.adapter);
      const document = structuredClone(controller.snapshot().draft);
      const events = JSON.stringify(controller.snapshot().events);
      await controller.save();
      await controller.save();
      controller.replaceEmpty();
      controller.importFile(JSON.stringify(sample.document));
      expect(stub.puts()).toBe(1);
      expect(controller.snapshot()).toMatchObject({
        editable: false,
        dirty: true,
        publication: { document, confirmedRev: null },
      });
      expect(controller.snapshot().draft).toEqual(document);
      expect(controller.snapshot().notice).not.toContain("已保存");
      expect(controller.snapshot().error).not.toContain("secret");
      expect(JSON.stringify(controller.snapshot().events)).toBe(events);
      controller.dispose();
    },
  );
  it.each([409, 503])(
    "keeps certified unpublished HTTP %s distinct from uncertainty",
    async (status) => {
      const stub = network(
        async () =>
          new Response(
            JSON.stringify({
              detail:
                status === 503
                  ? "Resource unavailable"
                  : "Timeline revision conflict",
            }),
            { status },
          ),
      );
      const controller = await load(stub.adapter);
      await controller.save();
      expect(controller.snapshot().publication).toBeNull();
      expect(controller.snapshot().editable).toBe(true);
      expect(stub.puts()).toBe(1);
      await controller.save();
      expect(stub.puts()).toBe(2);
      controller.dispose();
    },
  );
  it("keeps a retained draft read-only when GET only observes the old revision", async () => {
    const adapter = new TestAdapter();
    const controller = await load(adapter);
    adapter.save.mockRejectedValue(
      new DirectorError("发布结果不确定：停止重试，请由本机管理员核查"),
    );
    await controller.save();
    adapter.timeline.mockRejectedValueOnce(
      new DirectorError("服务暂不可用，尚未确认保存"),
    );
    await controller.reload();
    expect(controller.snapshot().publication).not.toBeNull();
    await controller.save();
    expect(adapter.save).toHaveBeenCalledTimes(1);
    await controller.reload();
    expect(controller.snapshot()).toMatchObject({
      publication: { confirmedRev: null },
      editable: false,
      dirty: true,
      documentKnown: true,
    });
    expect(controller.snapshot().draft?.edits).toHaveLength(1);
    await controller.save();
    expect(adapter.save).toHaveBeenCalledTimes(1);
    controller.dispose();
  });
  it("does not infer ownership of an unknown newly published revision", async () => {
    const adapter = new TestAdapter();
    const controller = await load(adapter);
    adapter.save.mockRejectedValue(new Error("response lost"));
    await controller.save();
    adapter.current = sample.combined;
    await controller.reload();
    expect(controller.snapshot()).toMatchObject({
      publication: null,
      documentKnown: false,
      editable: false,
    });
    expect(controller.snapshot().recoveryFile?.edits).toHaveLength(1);
    await controller.save();
    expect(adapter.save).toHaveBeenCalledTimes(1);
    controller.restoreRecovery();
    expect(controller.snapshot()).toMatchObject({
      editable: false,
      documentKnown: true,
      dirty: true,
    });
    expect(controller.snapshot().draft?.base_rev).toBe(2);
    expect(controller.snapshot().publicationBarrier).not.toBeNull();
    await controller.save();
    expect(adapter.save).toHaveBeenCalledTimes(1);
    controller.dispose();
  });
  it("recovers an acknowledged publication only after matching GET and retains all edits", async () => {
    const adapter = new TestAdapter();
    const controller = new DirectorController(new TestClock());
    await controller.connect(adapter);
    await controller.load(sample.timeline.game_id);
    sample.document.edits.forEach((edit) => controller.add(edit));
    adapter.timeline.mockRejectedValueOnce(new Error("GET unavailable"));
    await controller.save();
    expect(controller.snapshot().publication?.confirmedRev).toBe(2);
    await controller.reload();
    expect(controller.snapshot()).toMatchObject({
      publication: null,
      editable: true,
      dirty: false,
      documentKnown: true,
    });
    expect(controller.snapshot().draft).toEqual({
      ...sample.document,
      base_rev: 2,
    } as OverrideFile);
    controller.dispose();
  });
});
