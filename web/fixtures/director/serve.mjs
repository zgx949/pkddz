/** Controlled browser acceptance stub, NOT a production T24/T25 IO adapter.
 * Serves only immutable public-compiled fixture outputs and one publication.
 * Run: T30_FIXTURE_TOKEN=<throwaway-test-value> node .../fixtures/serve.mjs
 */
import { readFile, mkdir, writeFile } from "node:fs/promises";
import { createHash } from "node:crypto";
import { fileURLToPath } from "node:url";
import { resolve } from "node:path";
import { createServer } from "vite";
import { WebSocketServer } from "ws";
import Ajv2020 from "ajv/dist/2020.js";

const root = fileURLToPath(new URL("../../", import.meta.url));
const fixture = JSON.parse(
  await readFile(new URL("../../tests/director/fixtures/bot-replay.json", import.meta.url), "utf8"),
);
const schema = JSON.parse(
  await readFile(
    new URL("../../src/shared/contracts.schema.json", import.meta.url),
    "utf8",
  ),
);
const token = process.env.T30_FIXTURE_TOKEN;
if (!token) throw new Error("Explicit throwaway fixture credential required");
const output = process.env.T30_EVIDENCE_DIR ?? "/tmp/t30-browser-evidence";
await mkdir(output, { recursive: true });
const ajv = new Ajv2020({ strict: false, strictNumbers: true });
ajv.addSchema(schema, "contracts");
const validMessage = ajv.compile({ $ref: "contracts#/$defs/WsMessage" });
const validOverrides = ajv.compile({ $ref: "contracts#/$defs/OverrideFile" });
const canonical = (document) =>
  JSON.stringify([
    document.base_rev,
    document.edits.map((edit) => Object.entries(edit).sort()),
  ]);
const before = createHash("sha256").update(fixture.event_jsonl).digest("hex");
let timeline = fixture.timeline;
const audit = {
  source: fixture.source,
  fixtureOnly: true,
  before,
  after: before,
  http: [],
  commands: [],
  publications: [],
  handshakes: [],
};
const persist = () =>
  writeFile(
    resolve(output, "protocol-audit.json"),
    JSON.stringify(audit, null, 2),
  );
const json = (res, code, body) => {
  res.statusCode = code;
  res.setHeader("Content-Type", "application/json");
  res.setHeader("Cache-Control", "no-store");
  res.end(JSON.stringify(body));
};
const readBody = async (req) => {
  let body = "";
  for await (const part of req) {
    body += part;
    if (body.length > 65536) throw new Error("Too large");
  }
  return JSON.parse(body);
};
const server = await createServer({
  root,
  configFile: resolve(root, "vite.config.ts"),
  server: { host: "127.0.0.1", port: 5187, strictPort: true },
  plugins: [
    {
      name: "t30-controlled-fixture",
      configureServer(vite) {
        vite.middlewares.use(async (req, res, next) => {
          const url = new URL(req.url, "http://127.0.0.1:5187");
          if (!url.pathname.startsWith("/referee/")) return next();
          audit.http.push({
            method: req.method,
            path: url.pathname + url.search,
          });
          if (req.headers.authorization !== `Bearer ${token}`)
            return json(res, 401, { detail: "Unauthorized" });
          const base = `/referee/games/${fixture.timeline.game_id}`;
          if (req.method === "GET" && url.pathname === "/referee/tracks")
            return json(res, 200, [
              {
                id: "t30",
                name: "本机 BotDriver · 注入验收服务",
                total: 1,
                finished: 1,
              },
            ]);
          if (req.method === "GET" && url.pathname === "/referee/games")
            return json(res, 200, [
              { id: fixture.timeline.game_id, status: "FINISHED" },
            ]);
          if (req.method === "GET" && url.pathname === `${base}/events`)
            return json(res, 200, fixture.events);
          if (req.method === "GET" && url.pathname === `${base}/timeline`)
            return json(res, 200, timeline);
          if (req.method === "PUT" && url.pathname === `${base}/overrides`) {
            try {
              const document = await readBody(req);
              if (!validOverrides(document))
                return json(res, 422, { detail: "Invalid override" });
              if (document.base_rev !== timeline.rev)
                return json(res, 409, { detail: "Timeline revision conflict" });
              if (canonical(document) !== canonical(fixture.overrides))
                return json(res, 422, {
                  detail: "Fixture accepts exact public six-edit sample",
                });
              if (timeline.rev !== 1)
                return json(res, 503, { detail: "Resource unavailable" });
              timeline = fixture.combined;
              audit.publications.push(document);
              audit.after = createHash("sha256")
                .update(fixture.event_jsonl)
                .digest("hex");
              await persist();
              await writeFile(
                resolve(output, "saved-overrides.json"),
                JSON.stringify(document, null, 2),
              );
              return json(res, 200, { rev: timeline.rev });
            } catch {
              return json(res, 422, { detail: "Invalid fixture request" });
            }
          }
          return json(res, 404, { detail: "Not found" });
        });
      },
    },
  ],
});
const sockets = new WebSocketServer({
  noServer: true,
  handleProtocols: () => "pkddz-sync.v1",
});
const stages = new Set();
server.httpServer.on("upgrade", (req, socket, head) => {
  const url = new URL(req.url, "http://127.0.0.1:5187");
  if (url.pathname !== "/ws/sync") return;
  const protocols = String(req.headers["sec-websocket-protocol"] ?? "")
    .split(",")
    .map((part) => part.trim());
  const role = url.searchParams.get("role");
  const validRole = role === "director" || role === "stage";
  const auth =
    role === "stage" ||
    (protocols.includes("pkddz-sync.v1") &&
      protocols.includes(`pkddz-auth.${token}`));
  if (
    !validRole ||
    !auth ||
    url.searchParams.size !== 1 ||
    req.headers.origin !== "http://127.0.0.1:5187"
  ) {
    socket.end("HTTP/1.1 403 Forbidden\r\n\r\n");
    return;
  }
  sockets.handleUpgrade(req, socket, head, (client) => {
    audit.handshakes.push({
      role,
      authenticated: role === "director",
      syncProtocolOnly: true,
    });
    if (role === "stage") stages.add(client);
    client.on("close", () => {
      stages.delete(client);
      void persist();
    });
    client.on("message", (data, binary) => {
      try {
        const message = JSON.parse(data.toString());
        if (
          binary ||
          role !== "director" ||
          !validMessage(message) ||
          message.type === "event"
        ) {
          client.close(1008);
          return;
        }
        audit.commands.push(message);
        stages.forEach((stage) => {
          if (stage.readyState === 1) stage.send(JSON.stringify(message));
        });
        void persist();
      } catch {
        client.close(1003);
      }
    });
  });
});
await server.listen();
await persist();
console.log(
  "T30 controlled fixture at http://127.0.0.1:5187/director (not production backend)",
);
const stop = async () => {
  await persist();
  sockets.clients.forEach((client) => client.terminate());
  sockets.close();
  await server.close();
  process.exit(0);
};
process.once("SIGTERM", stop);
process.once("SIGINT", stop);
