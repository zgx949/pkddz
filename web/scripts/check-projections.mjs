/** Real tsc/Ajv regressions for the two compiler-only projection fixes. */
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readFile, writeFile, mkdir, mkdtemp } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { resolve, join } from "node:path";
import { tmpdir } from "node:os";
import ts from "typescript";
import Ajv2020 from "ajv/dist/2020.js";
import { forTypeCompiler } from "./schema-projection.mjs";

const root = fileURLToPath(new URL("../", import.meta.url));
const output = process.argv[2] ? resolve(process.argv[2]) : await mkdtemp(join(tmpdir(), "pkddz-projections-"));
await mkdir(output, { recursive: true });
const fixtures = join(root, "tests/contracts/typechecks");
const original = await readFile(join(root, "src/shared/types.ts"), "utf8");
const names = [
  "original-five",
  "expected-rejections",
  "prior-consumer",
  "positive",
  "additional-rejections",
];
const inputs = new Map(
  await Promise.all(
    names.map(async (name) => [
      name,
      await readFile(join(fixtures, `${name}.ts.txt`), "utf8"),
    ]),
  ),
);
const rows = [];

async function compile(name, text, types, expectedExit) {
  const folder = join(output, name);
  await mkdir(folder, { recursive: true });
  await writeFile(join(folder, "types.ts"), types);
  await writeFile(join(folder, "consumer.ts"), text);
  const command = [
    join(root, "node_modules/typescript/bin/tsc"),
    "--strict",
    "--noUncheckedIndexedAccess",
    "--noEmit",
    "--target",
    "ES2022",
    "--module",
    "ESNext",
    "--moduleResolution",
    "Bundler",
    "--skipLibCheck",
    join(folder, "consumer.ts"),
  ];
  const result = spawnSync(process.execPath, command, {
    cwd: root,
    encoding: "utf8",
    timeout: 30_000,
  });
  const row = {
    name,
    command: [process.execPath, ...command],
    exit: result.status,
    stdout: result.stdout,
    stderr: result.stderr,
  };
  rows.push(row);
  assert.equal(row.exit, expectedExit, JSON.stringify(row));
  return row;
}

try {
  for (const name of names) {
    const expected = name === "original-five" ? 2 : 0;
    const result = await compile(name, inputs.get(name), original, expected);
    assert.ok(!result.stdout.includes("TS2578"), JSON.stringify(result));
  }
  const directAdditional = inputs
    .get("additional-rejections")
    .replace(/^\/\/ @ts-expect-error[^\n]*\n/gm, "");
  await compile("additional-direct", directAdditional, original, 2);

  const mutants = new Map([
    [
      "empty-object-relaxed",
      original.replace(
        /export interface PausePayload \{[\s\S]*?\n\}/,
        "export interface PausePayload {}",
      ),
    ],
    [
      "event-index-restored",
      original.replace(
        /export type Event =([\s\S]*?);/,
        "export type Event = ($1) & { [key: string]: unknown };",
      ),
    ],
    [
      "json-unknown",
      original.replace(
        /export type JsonValue =[\s\S]*?\n    \};/,
        "export type JsonValue = unknown;",
      ),
    ],
    [
      "scores-array",
      original.replace(
        "export type Scores = [number, number, number];",
        "export type Scores = number[];",
      ),
    ],
    [
      "pass-allowed",
      original.replace(
        'export type PatternKind1 =\n  | "single"',
        'export type PatternKind1 =\n  | "pass"\n  | "single"',
      ),
    ],
    [
      "sfx-unknown",
      original.replace(
        "export interface SfxPayload {\n  [k: string]: JsonValue;",
        "export interface SfxPayload {\n  [k: string]: unknown;",
      ),
    ],
    ["missing-track", original.replace("  | CameraClip\n", "")],
    ["missing-op", original.replace("  | SetCameraEdit\n", "")],
    [
      "missing-ws",
      original.replace(
        "PlayheadMessage | CameraOverrideMessage | LoadMessage | EventMessage",
        "PlayheadMessage | CameraOverrideMessage | LoadMessage",
      ),
    ],
  ]);
  for (const [name, types] of mutants) {
    assert.notEqual(types, original, `Mutation did not apply: ${name}`);
    const parsed = ts.createSourceFile(
      "types.ts",
      types,
      ts.ScriptTarget.Latest,
      true,
    );
    assert.equal(
      parsed.parseDiagnostics.length,
      0,
      `Mutation must remain valid TypeScript: ${name}`,
    );
    const input =
      name === "empty-object-relaxed" || name === "event-index-restored"
        ? inputs.get("expected-rejections")
        : inputs.get("prior-consumer");
    const row = await compile(`mutant-${name}`, input, types, 2);
    if (name === "empty-object-relaxed" || name === "event-index-restored") {
      assert.ok(row.stdout.includes("TS2578"), JSON.stringify(row));
    }
  }

  // Unconstrained, open and pattern-constrained objects must retain their source shape.
  for (const schema of [
    {},
    { type: "object" },
    { type: "object", properties: {}, additionalProperties: true },
    {
      type: "object",
      additionalProperties: false,
      patternProperties: { "^x": { type: "string" } },
    },
  ]) {
    assert.deepEqual(forTypeCompiler(schema, {}), schema);
  }
  const closed = {
    type: "object",
    properties: {},
    additionalProperties: false,
  };
  const before = JSON.stringify(closed);
  assert.deepEqual(forTypeCompiler(closed, {}).patternProperties, {
    ".*": false,
  });
  assert.equal(JSON.stringify(closed), before);

  const schema = JSON.parse(
    await readFile(join(root, "src/shared/contracts.schema.json"), "utf8"),
  );
  const ajv = new Ajv2020({ strict: false, strictNumbers: true });
  ajv.addSchema(schema, "contracts");
  const emitted = ts.transpileModule(inputs.get("original-five"), {
    compilerOptions: { module: ts.ModuleKind.ESNext },
  }).outputText;
  const values = await import(
    `data:text/javascript;base64,${Buffer.from(emitted).toString("base64")}`
  );
  for (const [name, value] of Object.entries(values)) {
    const type = name === "extraEvent" ? "Event" : "Clip";
    assert.equal(
      ajv.validate({ $ref: `contracts#/$defs/${type}` }, value),
      false,
      name,
    );
  }
  const nested = { type: "event", game_id: "g", event: values.extraEvent };
  assert.equal(
    ajv.validate({ $ref: "contracts#/$defs/WsMessage" }, nested),
    false,
  );
  const summary = {
    compileCases: rows.length,
    originalInvalidExit: 2,
    expectedRejectionsExit: 0,
    positiveExit: 0,
    mutantsRejected: mutants.size,
    runtimeOriginalRejected: Object.keys(values).length,
    runtimeNestedRejected: true,
    projectionGuardsPassed: true,
  };
  await writeFile(
    join(output, "results.json"),
    JSON.stringify({ summary, rows }, null, 2) + "\n",
  );
  process.stdout.write(JSON.stringify(summary) + "\n");
} finally {
  await writeFile(
    join(output, "compile-log.json"),
    JSON.stringify(rows, null, 2) + "\n",
  );
}
