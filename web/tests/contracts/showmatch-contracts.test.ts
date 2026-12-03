// @vitest-environment node
import { spawnSync } from "node:child_process";
import { readFileSync, mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { resolve, join } from "node:path";
import Ajv2020 from "ajv/dist/2020.js";
import { expect, it } from "vitest";
import schema from "../../src/shared/contracts.schema.json";
import * as samples from "../../src/shared/contract-samples";
const ajv = new Ajv2020({ strict: false, strictNumbers: true });
ajv.addSchema(schema, "s3");
it.each([
  ["ShowmatchTimeline", samples.showmatch_timeline],
  ["ShowmatchLive", samples.showmatch_live],
  ["ShowmatchServiceStatus", samples.showmatch_service],
  ["ShowmatchServiceStatus", samples.showmatch_empty_service],
  ["ShowmatchStatus", samples.showmatch_status],
])("validates actual model_dump sample %s", (name, sample) => {
  const validate = ajv.compile({ $ref: `s3#/$defs/${name}` });
  expect(validate(sample), JSON.stringify(validate.errors)).toBe(true);
});
it("compiles positive and rejection consumers with real tsc", () => {
  const cache = resolve("node_modules/.cache");
  mkdirSync(cache, { recursive: true });
  const directory = mkdtempSync(join(cache, "s3-types-"));
  writeFileSync(join(directory, "types.ts"), readFileSync("src/shared/types.ts"));
  for (const name of ["showmatch-positive", "showmatch-rejections"]) {
    const source = readFileSync(`tests/contracts/typechecks/${name}.ts.txt`, "utf8");
    writeFileSync(join(directory, "consumer.ts"), source);
    const result = compile(directory);
    expect(result.status, result.stdout + result.stderr).toBe(0);
  }
  const rejection = readFileSync("tests/contracts/typechecks/showmatch-rejections.ts.txt",
    "utf8").replace(/^\s*\/\/ @ts-expect-error[^\n]*\n/gm, "");
  writeFileSync(join(directory, "consumer.ts"), rejection);
  const result = compile(directory);
  expect(result.status).toBe(2);
  expect(result.stdout.match(/error TS/g)?.length).toBeGreaterThanOrEqual(8);
}, 60000);
function compile(directory: string) {
  return spawnSync(process.execPath, ["node_modules/typescript/bin/tsc",
    "--strict", "--noUncheckedIndexedAccess", "--noEmit", "--skipLibCheck",
    "--target", "ES2022", "--moduleResolution", "Bundler", "--module", "ESNext",
    join(directory, "consumer.ts")], { encoding: "utf8", timeout: 20000 });
}
