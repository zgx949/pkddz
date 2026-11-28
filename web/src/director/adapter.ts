/** Narrow referee IO. Credentials stay inside this adapter's memory. */
import type { Event, OverrideFile, Timeline, WsMessage } from "../shared/types";
import {
  decodeEvents,
  decodeMessage,
  decodeOverrides,
  decodeTimeline,
  DirectorError,
} from "./contracts";

export interface TrackSummary {
  id: string;
  name: string;
  total: number;
  finished: number;
}
export interface GameSummary {
  id: string;
  status: string;
}
export type DirectorCommand = Exclude<WsMessage, { type: "event" }>;
export interface SyncConnection {
  send(message: DirectorCommand): void;
  close(): void;
}
export interface SyncHandlers {
  event(event: Event): void;
  status(status: "connecting" | "connected" | "disconnected" | "failed"): void;
}
export interface DirectorAdapter {
  tracks(signal: AbortSignal): Promise<TrackSummary[]>;
  games(track: string, signal: AbortSignal): Promise<GameSummary[]>;
  events(game: string, signal: AbortSignal): Promise<Event[]>;
  timeline(game: string, signal: AbortSignal): Promise<Timeline>;
  save(
    game: string,
    document: OverrideFile,
    signal: AbortSignal,
  ): Promise<number>;
  connect(handlers: SyncHandlers): SyncConnection;
}
export interface NetworkOptions {
  origin?: string;
  token: string;
  fetch?: typeof fetch;
  socket?: (url: string, protocols: string[]) => WebSocket;
}

function records(value: unknown): Record<string, unknown>[] {
  if (
    !Array.isArray(value) ||
    value.some((row) => row === null || typeof row !== "object")
  ) {
    throw new DirectorError("目录响应无效");
  }
  return value as Record<string, unknown>[];
}

export function createNetworkAdapter(options: NetworkOptions): DirectorAdapter {
  if (
    !/^[\x21-\x7e]+$/.test(options.token) ||
    /[(),/:;<=>?@[\]{}\\"]/.test(options.token)
  ) {
    throw new DirectorError("请输入有效裁判凭证");
  }
  const origin = new URL(options.origin ?? window.location.origin);
  if (
    !["http:", "https:"].includes(origin.protocol) ||
    origin.username ||
    origin.password ||
    origin.search ||
    origin.hash ||
    origin.pathname !== "/"
  ) {
    throw new DirectorError("服务地址须为 HTTP 或 HTTPS origin");
  }
  const request = async (
    path: string,
    signal: AbortSignal,
    document?: OverrideFile,
  ): Promise<unknown> => {
    const response = await (options.fetch ?? fetch)(new URL(path, origin), {
      method: document ? "PUT" : "GET",
      signal,
      cache: "no-store",
      headers: {
        Authorization: `Bearer ${options.token}`,
        ...(document ? { "Content-Type": "application/json" } : {}),
      },
      ...(document ? { body: JSON.stringify(decodeOverrides(document)) } : {}),
    });
    if (!response.ok) {
      if (response.status === 409)
        throw new DirectorError("版本冲突：请重新载入并核对覆盖文件");
      if (response.status === 503) {
        const body: unknown = await response.json().catch(() => null);
        if (
          body &&
          typeof body === "object" &&
          "detail" in body &&
          body.detail === "Override publication outcome uncertain"
        ) {
          throw new DirectorError(
            "发布结果不确定：停止重试，请由本机管理员核查",
          );
        }
        throw new DirectorError("服务暂不可用，尚未确认保存");
      }
      throw new DirectorError(`请求未完成（HTTP ${response.status}）`);
    }
    return response.json();
  };
  const path = (game: string, resource: string) =>
    `/referee/games/${encodeURIComponent(game)}/${resource}`;
  return {
    async tracks(signal) {
      return records(await request("/referee/tracks", signal)).map((row) => {
        if (
          typeof row.id !== "string" ||
          typeof row.name !== "string" ||
          !Number.isSafeInteger(row.total) ||
          !Number.isSafeInteger(row.finished)
        )
          throw new DirectorError("赛道响应无效");
        return {
          id: row.id,
          name: row.name,
          total: row.total as number,
          finished: row.finished as number,
        };
      });
    },
    async games(track, signal) {
      return records(
        await request(
          `/referee/games?track_id=${encodeURIComponent(track)}`,
          signal,
        ),
      ).map((row) => {
        if (typeof row.id !== "string" || typeof row.status !== "string")
          throw new DirectorError("对局响应无效");
        return { id: row.id, status: row.status };
      });
    },
    async events(game, signal) {
      return decodeEvents(
        await request(path(game, "events?from_seq=0"), signal),
        game,
      );
    },
    async timeline(game, signal) {
      return decodeTimeline(await request(path(game, "timeline"), signal));
    },
    async save(game, document, signal) {
      const result = await request(path(game, "overrides"), signal, document);
      if (
        !result ||
        typeof result !== "object" ||
        !("rev" in result) ||
        !Number.isSafeInteger(result.rev) ||
        result.rev !== document.base_rev + 1
      )
        throw new DirectorError("保存响应版本无效，尚未确认保存");
      return result.rev as number;
    },
    connect(handlers) {
      const url = new URL("/ws/sync?role=director", origin);
      url.protocol = origin.protocol === "https:" ? "wss:" : "ws:";
      handlers.status("connecting");
      const socket = (
        options.socket ??
        ((address, protocols) => new WebSocket(address, protocols))
      )(url.href, ["pkddz-sync.v1", `pkddz-auth.${options.token}`]);
      let closed = false;
      socket.onopen = () => {
        if (!closed) handlers.status("connected");
      };
      socket.onerror = () => {
        if (!closed) handlers.status("failed");
      };
      socket.onclose = () => {
        if (!closed) handlers.status("disconnected");
      };
      socket.onmessage = (event) => {
        if (closed) return;
        try {
          if (typeof event.data !== "string")
            throw new DirectorError("同步消息格式无效");
          const message = decodeMessage(JSON.parse(event.data));
          if (message.type !== "event") throw new DirectorError("同步方向无效");
          handlers.event(message.event);
        } catch {
          handlers.status("failed");
          socket.close(1008);
        }
      };
      return {
        send(message) {
          decodeMessage(message);
          if (closed || socket.readyState !== 1) return;
          socket.send(JSON.stringify(message));
        },
        close() {
          closed = true;
          socket.onopen =
            socket.onerror =
            socket.onclose =
            socket.onmessage =
              null;
          socket.close();
        },
      };
    },
  };
}
