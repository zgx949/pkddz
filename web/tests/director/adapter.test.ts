import { describe, expect, it, vi } from "vitest";
import { createNetworkAdapter } from "../../src/director/session/adapter";
import { decodeMessage, decodeOverrides, decodeTimeline } from "../../src/director/editor/contracts";
import { sample } from "./test-support";

function socketDouble() {
  const socket = {
    readyState: 1,
    onopen: null,
    onerror: null,
    onclose: null,
    onmessage: null,
    close: vi.fn(),
    send: vi.fn(),
  } as unknown as WebSocket;
  return socket;
}
describe("narrow authenticated IO", () => {
  it("uses exact frozen REST routes, only PUT OverrideFile and memory Bearer", async () => {
    const persist = vi.fn();
    vi.stubGlobal("localStorage", { setItem: persist });
    vi.stubGlobal("sessionStorage", { setItem: persist });
    const replies = [[], [], sample.events, sample.timeline, { rev: 2 }];
    const fetcher = vi.fn(
      async () =>
        new Response(JSON.stringify(replies.shift()), { status: 200 }),
    );
    const adapter = createNetworkAdapter({
      origin: "http://127.0.0.1:5187",
      token: "secret-123",
      fetch: fetcher as typeof fetch,
    });
    const signal = new AbortController().signal;
    await adapter.tracks(signal);
    await adapter.games("track a", signal);
    await adapter.events(sample.timeline.game_id, signal);
    await adapter.timeline(sample.timeline.game_id, signal);
    await adapter.save(sample.timeline.game_id, sample.document, signal);
    const calls = fetcher.mock.calls as unknown as [URL, RequestInit][];
    expect(calls.map(([url]) => url.pathname + url.search)).toEqual([
      "/referee/tracks",
      "/referee/games?track_id=track%20a",
      `/referee/games/${sample.timeline.game_id}/events?from_seq=0`,
      `/referee/games/${sample.timeline.game_id}/timeline`,
      `/referee/games/${sample.timeline.game_id}/overrides`,
    ]);
    expect(calls.map(([, init]) => init.method)).toEqual([
      "GET",
      "GET",
      "GET",
      "GET",
      "PUT",
    ]);
    expect(
      calls.every(
        ([, init]) =>
          (init.headers as Record<string, string>).Authorization ===
            "Bearer secret-123" &&
          init.signal === signal &&
          init.cache === "no-store",
      ),
    ).toBe(true);
    expect(JSON.parse(calls[4]![1].body as string)).toEqual(sample.document);
    expect(persist).not.toHaveBeenCalled();
    vi.unstubAllGlobals();
  });
  it("uses Q019 two subprotocols without URL credentials, closes and detaches handlers", () => {
    const socket = socketDouble();
    const factory = vi.fn(() => socket);
    const event = vi.fn();
    const status = vi.fn();
    const adapter = createNetworkAdapter({
      origin: "https://localhost:5187",
      token: "secret-123",
      socket: factory,
    });
    const connection = adapter.connect({ event, status });
    expect(factory).toHaveBeenCalledWith(
      "wss://localhost:5187/ws/sync?role=director",
      ["pkddz-sync.v1", "pkddz-auth.secret-123"],
    );
    socket.onopen?.call(socket, new globalThis.Event("open"));
    expect(status).toHaveBeenLastCalledWith("connected");
    socket.onmessage?.call(
      socket,
      new MessageEvent("message", {
        data: JSON.stringify({
          type: "event",
          game_id: sample.timeline.game_id,
          event: sample.events[0],
        }),
      }),
    );
    expect(event).toHaveBeenCalledWith(sample.events[0]);
    connection.send({ type: "camera_override", camera: null });
    expect(socket.send).toHaveBeenLastCalledWith(
      '{"type":"camera_override","camera":null}',
    );
    connection.close();
    expect(socket.close).toHaveBeenCalled();
    expect(socket.onmessage).toBeNull();
  });
  it.each([
    "not JSON",
    JSON.stringify({ type: "load", game_id: "g", timeline_rev: 1 }),
    JSON.stringify({
      type: "event",
      game_id: "other",
      event: sample.events[0],
    }),
  ])("rejects malformed or reverse-direction frame %s", (data) => {
    const socket = socketDouble();
    const status = vi.fn();
    const event = vi.fn();
    createNetworkAdapter({
      origin: "http://localhost:1",
      token: "secret",
      socket: () => socket,
    }).connect({ status, event });
    socket.onmessage?.call(socket, new MessageEvent("message", { data }));
    expect(status).toHaveBeenLastCalledWith("failed");
    expect(socket.close).toHaveBeenCalledWith(1008);
    expect(event).not.toHaveBeenCalled();
  });
  it.each([
    [409, { detail: "secret" }, "版本冲突"],
    [503, { detail: "Resource unavailable" }, "尚未确认保存"],
    [
      503,
      { detail: "Override publication outcome uncertain" },
      "发布结果不确定",
    ],
    [401, { detail: "secret" }, "HTTP 401"],
  ])(
    "summarizes HTTP %s without echoing untrusted detail",
    async (status, body, expected) => {
      const adapter = createNetworkAdapter({
        origin: "http://localhost:1",
        token: "secret",
        fetch: vi.fn(
          async () =>
            new Response(JSON.stringify(body), { status: Number(status) }),
        ) as typeof fetch,
      });
      await expect(
        adapter.save("g", sample.document, new AbortController().signal),
      ).rejects.toThrow(String(expected));
    },
  );
  it("validates all three frozen boundaries, semantic coverage and finite WS bounds", () => {
    expect(() => decodeOverrides({ ...sample.document, events: [] })).toThrow();
    expect(() =>
      decodeTimeline({
        ...sample.timeline,
        seats: [
          sample.timeline.seats[0],
          sample.timeline.seats[0],
          sample.timeline.seats[2],
        ],
      }),
    ).toThrow();
    const broken = structuredClone(sample.timeline);
    broken.clips.find((clip) => clip.track === "overlay")!.duration_ms++;
    expect(() => decodeTimeline(broken)).toThrow();
    const playhead = {
      type: "playhead",
      game_id: "g",
      timeline_rev: 1,
      playing: false,
      t_ms: 0,
      rate: 0.5,
      sent_at: 0,
    };
    for (const patch of [
      { rate: 0.49 },
      { rate: 8.01 },
      { t_ms: -1 },
      { t_ms: 0.5 },
      { sent_at: -1 },
      { playing: 1 },
      { sent_at: Infinity },
      { token: "secret" },
    ])
      expect(() => decodeMessage({ ...playhead, ...patch })).toThrow();
    expect(decodeMessage({ ...playhead, rate: 8 })).toMatchObject({ rate: 8 });
  });
});
