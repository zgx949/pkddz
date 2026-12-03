// @vitest-environment node
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { expect, it } from "vitest";
import schema from "../../src/shared/contracts.schema.json";
const BASE = "c46ab6af4ac49b318a6ad32d164f53477e480e8a";
it("preserves old definitions and links the old Timeline exactly", () => {
  const bytes = execFileSync("git", ["show",
    `${BASE}:web/src/shared/contracts.schema.json`], { encoding: "utf8" });
  const old = JSON.parse(bytes) as typeof schema;
  for (const [name, value] of Object.entries(old.$defs))
    expect(schema.$defs[name as keyof typeof schema.$defs], name).toEqual(value);
  expect(schema.$defs.ShowmatchPlaySegment.properties.timeline)
    .toEqual({ $ref: "#/$defs/Timeline" });
});
it("leaves old samples byte-for-byte in the appended sample output", () => {
  const old = execFileSync("git", ["show",
    `${BASE}:web/src/shared/contract-samples.ts`],
    { encoding: "utf8" });
  const current = readFileSync("src/shared/contract-samples.ts", "utf8");
  expect(current.startsWith(old)).toBe(true);
  expect(JSON.stringify(schema)).not.toContain('"Header"');
  expect(JSON.stringify(schema)).not.toContain('"seed_text"');
});
