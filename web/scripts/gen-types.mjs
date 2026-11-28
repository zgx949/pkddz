/** Only the backend exporter and the approved wire schema supply domain types. */
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { readFile, mkdir, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { resolve, join } from "node:path";
import { compile } from "json-schema-to-typescript";

const webRoot = fileURLToPath(new URL("../", import.meta.url));
const repoRoot = resolve(webRoot, "..");
const wirePath = join(repoRoot, "docs/schemas/wire-v0.6.schema.json");
const args = process.argv.slice(2);
const isCheck = args.includes("--check");
const outputIndex = args.indexOf("--out-dir");
if (outputIndex !== -1 && !args[outputIndex + 1]) {
  throw new Error("--out-dir requires a directory");
}
const outputDir =
  outputIndex === -1
    ? join(webRoot, "src/shared")
    : resolve(args[outputIndex + 1]);

export function normalizeSchema(value) {
  if (Array.isArray(value)) return value.map(normalizeSchema);
  if (value === null || typeof value !== "object") return value;
  return Object.fromEntries(
    Object.keys(value)
      .sort()
      .map((key) => [key, normalizeSchema(value[key])]),
  );
}

// Pydantic uses 2020-12 prefixItems. The compiler consumes draft-07 tuple items;
// validation keeps the original 2020-12 schema, so no runtime constraint is lost.
function intersectProperty(base, constraint) {
  const resolved = definitions[base.$ref?.split("/").at(-1)] ?? base;
  if (constraint.not && "const" in constraint.not && resolved.enum) {
    return {
      ...resolved,
      enum: resolved.enum.filter((value) => value !== constraint.not.const),
    };
  }
  throw new Error("Unsupported property intersection in authoritative schema");
}

function expandObjectIntersection(schema) {
  if (schema.allOf?.length !== 2) return schema;
  const [first, constraint] = schema.allOf;
  const base = definitions[first.$ref?.split("/").at(-1)];
  if (base?.type !== "object" || !constraint.properties) return schema;
  const properties = { ...base.properties };
  for (const [key, value] of Object.entries(constraint.properties)) {
    properties[key] = intersectProperty(properties[key], value);
  }
  const { allOf, ...rest } = schema;
  const { title, ...baseBody } = base;
  return { ...baseBody, ...rest, properties };
}

function forTypeCompiler(value) {
  if (Array.isArray(value)) return value.map(forTypeCompiler);
  if (value === null || typeof value !== "object") return value;
  const { prefixItems, $schema, ...rest } = expandObjectIntersection(value);
  const normalized = Object.fromEntries(
    Object.entries(rest).map(([key, item]) => [key, forTypeCompiler(item)]),
  );
  if (prefixItems) {
    normalized.additionalItems = normalized.items ?? true;
    if (normalized.maxItems === prefixItems.length) {
      normalized.additionalItems = false;
    }
    normalized.items = prefixItems.map(forTypeCompiler);
  }
  return normalized;
}

const wireBytes = await readFile(wirePath);
const wireHash = createHash("sha256").update(wireBytes).digest("hex");
const wire = JSON.parse(wireBytes.toString("utf8"));
const exported = JSON.parse(
  execFileSync("uv", ["run", "python", "web/scripts/export_contracts.py"], {
    cwd: repoRoot,
    encoding: "utf8",
    maxBuffer: 10 * 1024 * 1024,
  }),
);

const definitions = { ...wire.$defs };
const sameSchema = (left, right) =>
  JSON.stringify(normalizeSchema(left)) ===
  JSON.stringify(normalizeSchema(right));
function addDefinition(name, schema) {
  if (definitions[name] && !sameSchema(definitions[name], schema)) {
    throw new Error(`Conflicting authoritative definition: ${name}`);
  }
  definitions[name] = schema;
}
function addBackendRoot(name, schema) {
  const { $defs = {}, ...root } = schema;
  for (const [definition, value] of Object.entries($defs)) {
    // I1: Pydantic loses this alias's body in the real TypedDict export. Python
    // proves alias identity from the actual annotations; Q020 supplies its body.
    if (definition === "JsonValue" && Object.keys(value).length === 0) {
      if (
        !exported.referee_json_value_fields?.length ||
        !definitions.JsonValue?.anyOf
      ) {
        throw new Error("Cannot resolve the actual pydantic.JsonValue alias");
      }
      continue;
    }
    addDefinition(definition, value);
  }
  if (name === "Event") {
    // Preserve Q020's required-discriminator wrapper while proving the real
    // ten-branch union and every imported definition have not drifted.
    if (!sameSchema(definitions.Event?.allOf?.[0], root)) {
      throw new Error("The approved Event union differs from the real backend");
    }
    return;
  }
  // The public alias is derived from the public function's real return annotation.
  addDefinition(name, { ...root, title: name });
}
addBackendRoot("Event", exported.event);
addBackendRoot("RefereeView", exported.referee);

const names = [
  "Event",
  "RefereeView",
  "Timeline",
  "Clip",
  "Marker",
  "OverlayPayload",
  "OverrideFile",
  "WsMessage",
];
for (const name of names) {
  if (!definitions[name])
    throw new Error(`Missing authoritative schema: ${name}`);
}
const combined = normalizeSchema({
  $schema: "https://json-schema.org/draft/2020-12/schema",
  $comment: `Source wire-v0.6 SHA256 ${wireHash}. Event union and all imported backend definitions verified against the real validation-mode TypeAdapter export. RefereeView pydantic.JsonValue identity verified in actual annotations: ${exported.referee_json_value_fields.join(", ")}; the empty alias schema is resolved using Q020's explicit recursive JsonValue.`,
  title: "WireContracts",
  anyOf: names.map((name) => ({ $ref: `#/$defs/${name}` })),
  $defs: definitions,
});
const banner =
  "/** Generated by npm run gen:types. Do not edit. Sources: backend Pydantic/T09 + docs/schemas/wire-v0.6.schema.json. */";
const types = await compile(forTypeCompiler(combined), "WireContracts", {
  bannerComment: banner,
  unknownAny: true,
  style: { singleQuote: false, printWidth: 88, trailingComma: "all" },
});
if (/\bany\b/.test(types))
  throw new Error("Generated contracts must not contain any");

const samples = exported.samples;
const payloads = exported.overlay_examples.flatMap((example) =>
  example.clips.map((clip) => clip.payload),
);
const fixtures =
  `${banner}\nimport type { Event, OverlayPayload, RefereeView, Timeline } from "./types";\n\n` +
  `export const backendEvents = ${JSON.stringify(samples.events, null, 2)} satisfies Event[];\n\n` +
  `export const refereeView = ${JSON.stringify(samples.referee_view, null, 2)} satisfies RefereeView;\n\n` +
  `export const overlayPayloads = ${JSON.stringify(payloads, null, 2)} satisfies OverlayPayload[];\n\n` +
  `export const overlayExamples = ${JSON.stringify(exported.overlay_examples, null, 2)} satisfies Timeline[];\n`;
const files = new Map([
  ["types.ts", types],
  ["contract-samples.ts", fixtures],
  ["contracts.schema.json", JSON.stringify(combined, null, 2) + "\n"],
]);
if (!isCheck) await mkdir(outputDir, { recursive: true });
for (const [name, content] of files) {
  const path = join(outputDir, name);
  if (isCheck) {
    if ((await readFile(path, "utf8")) !== content)
      throw new Error(`Stale generated output: ${name}`);
  } else {
    await writeFile(path, content, "utf8");
  }
}
process.stdout.write(
  `Verified ${files.size} generated artifacts${isCheck ? " (no changes)" : ""}.\n`,
);
