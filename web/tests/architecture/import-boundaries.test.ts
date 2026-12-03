// @vitest-environment node
import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { boundaryViolations, moduleSpecifiers } from "./import-boundaries";

const web = fileURLToPath(new URL("../../", import.meta.url));
function sources(directory: string): string[] {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const path = join(directory, entry.name);
    return entry.isDirectory() ? sources(path) : /\.tsx?$/.test(entry.name) ? [path] : [];
  }).sort();
}
const forms = [
  (path: string) => `import { value } from "${path}";`,
  (path: string) => `export { value } from "${path}";`,
  (path: string) => `const value = import("${path}");`,
];
const forbidden = [
  ...["pages", "arena", "showmatch", "controls", "table", "audit", "director", "audio", "stage", "api", "timeline"]
    .map((layer) => ["shared", layer]),
  ...["pages", "arena", "showmatch", "controls", "table", "audit", "director", "audio", "stage", "api"]
    .map((layer) => ["timeline", layer]),
  ...["pages", "controls", "table", "director", "stage"].map((layer) => ["api", layer]),
  ...["arena", "showmatch", "controls", "table", "audit", "director", "audio", "stage"]
    .map((layer) => [layer, "pages"]),
];

describe("frontend import boundaries", () => {
  it("keeps every production module inside its allowed layers", () => {
    const violations = sources(join(web, "src")).flatMap((path) =>
      boundaryViolations(relative(web, path), readFileSync(path, "utf8")));
    expect(violations).toEqual([]);
  });

  it.each(forbidden)("rejects %s -> %s in all three import forms", (from, to) => {
    for (const form of forms) {
      expect(boundaryViolations(`src/${from}/module.ts`, form(`../${to}/module`))).toHaveLength(1);
    }
  });

  it.each(["tests", "fixtures"])("rejects production imports of %s", (root) => {
    for (const form of forms) {
      expect(boundaryViolations("src/main.tsx", form(`../${root}/sample`))).toHaveLength(1);
      expect(boundaryViolations("src/audio/transport/media.ts", form(`../../../${root}/sample?url`))).toHaveLength(1);
    }
  });

  it.each([
    ["pages", "arena"], ["arena", "api"], ["api", "shared"],
    ["timeline", "shared"], ["shared", "shared"],
  ])("allows %s -> %s in all three import forms", (from, to) => {
    for (const form of forms) {
      expect(boundaryViolations(`src/${from}/module.ts`, form(`../${to}/value`))).toEqual([]);
    }
  });

  it("parses type imports, star reexports and literal template imports", () => {
    const source = 'import type { T } from "../pages/App"; export * from "../pages/App"; import(`../pages/App`);';
    expect(boundaryViolations("src/shared/value.ts", source)).toHaveLength(3);
  });

  it("normalizes paths and Vite queries before checking boundaries", () => {
    expect(boundaryViolations("src/shared/value.ts", 'import("/src/table/cards/Cards?url");')).toHaveLength(1);
    expect(boundaryViolations("src/api/arena/api.ts", 'export * from "../../arena/../pages/App";')).toHaveLength(1);
  });

  it("ignores comments, ordinary strings and external modules", () => {
    const source = '// import("../pages/App")\nconst text = "import(../pages/App)"; import ts from "typescript";';
    expect(moduleSpecifiers(source)).toEqual(["typescript"]);
    expect(boundaryViolations("src/shared/value.ts", source)).toEqual([]);
  });
});
