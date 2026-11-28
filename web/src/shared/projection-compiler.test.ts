// @vitest-environment node
import { spawnSync } from "node:child_process";
import { mkdir, mkdtemp } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { join } from "node:path";
import { expect, it } from "vitest";

it("rejects the original projection holes with real tsc, preserves legal inputs and detects type degradation", async () => {
  const webRoot = fileURLToPath(new URL("../../", import.meta.url));
  const cache = join(webRoot, "node_modules/.cache");
  await mkdir(cache, { recursive: true });
  const output = await mkdtemp(join(cache, "t28-projections-"));
  const result = spawnSync(
    process.execPath,
    ["scripts/check-projections.mjs", output],
    { cwd: webRoot, encoding: "utf8", timeout: 60_000 },
  );
  expect(result.status, result.stdout + result.stderr).toBe(0);
  expect(result.stdout).toContain('"mutantsRejected":9');
  expect(result.stdout).toContain('"runtimeOriginalRejected":5');
}, 65_000);
