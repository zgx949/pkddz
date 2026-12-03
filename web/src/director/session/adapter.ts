import { refereeRequest } from "./http";
import { decodeAgentLogs, logQuery, type AgentLogReader } from "../../audit/agent-logs/agent-logs";
/** Narrow referee IO. Credentials stay inside this adapter's memory. */
import type { Event, OverrideFile, Timeline, WsMessage } from "../../shared/types";
import {
  decodeEvents,
  decodeMessage,
  decodeTimeline,
  DirectorError,
} from "../editor/contracts";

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
  agentLogs?: AgentLogReader;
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
  const request = refereeRequest({
    origin,
    token: options.token,
    fetch: options.fetch ?? fetch,
  });
  const path = (game: string, resource: string) =>
    `/referee/games/${encodeURIComponent(game)}/${resource}`;
  return {
    async agentLogs(game, filters, after, signal) {
      return decodeAgentLogs(await request(path(game, `llm-calls?${logQuery(filters, after)}`), signal), after);
    },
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
        Object.keys(result).length !== 1 ||
        !("rev" in result) ||
        !Number.isSafeInteger(result.rev) ||
        result.rev !== document.base_rev + 1
      )
        throw new DirectorError("保存响应版本无效，尚未确认保存", "uncertain");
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
