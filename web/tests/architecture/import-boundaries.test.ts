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
  (path: string) => `import { value } from ${JSON.stringify(path)};`,
  (path: string) => `export { value } from ${JSON.stringify(path)};`,
  (path: string) => `const value = import(${JSON.stringify(path)});`,
  (path: string) => `const value = import(\`${path.replaceAll("\\", "\\\\")}\`);`,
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

  it.each(forbidden)("rejects %s -> %s in all supported import forms", (from, to) => {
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
  ])("allows %s -> %s in all supported import forms", (from, to) => {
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

  it.each([
    "/tests/sample.ts",
    "/fixtures/sample.ts",
    "/src/shared/../pages/App.tsx",
    "/src/./pages/App.tsx",
    "/src/../tests/sample.ts",
    "/src/../fixtures/sample.ts",
    "//tests//nested/../sample.ts?url#hash",
    "/other/../../fixtures/sample.ts",
    "/../../tests/sample.ts",
    "../../../../tests/sample.ts",
    "\\tests\\sample.ts",
    "\\src\\shared\\..\\pages\\App.tsx",
    "..\\..\\tests\\sample.ts",
    ".\\..\\..\\fixtures\\sample.ts",
    "/src/shared/../pages/App.tsx?raw#hash",
    "/src/../tests/sample.ts#fragment",
  ])("rejects forbidden normalized local path %s in every import form", (path) => {
    for (const form of forms) {
      expect(boundaryViolations("src/shared/value.ts", form(path))).toHaveLength(1);
    }
  });

  it.each([
    ["src/api/arena/api.ts", "/src/shared/../controls/settings/ProviderSettings.tsx"],
    ["src/timeline/value.ts", "/src/shared/../api/arena/api.ts"],
    ["src/audio/controller.ts", "/src/shared/../pages/App.tsx"],
  ])("checks the real target layer of %s -> %s", (importer, path) => {
    for (const form of forms) {
      expect(boundaryViolations(importer, form(path))).toHaveLength(1);
    }
  });

  it.each([
    "/@fs//abs/repo/web/tests/sample.ts?raw#hash",
    "/@fs//abs/repo/web/fixtures/preview.tsx",
    "/@fs//abs/repo/web/src/pages/App.tsx",
    "/@fs/abs/repo/web/src/shared/types.ts",
    "/abs/repo/web/tests/sample.ts",
    "/abs/repo/web/fixtures/preview.tsx",
    "/abs/repo/web/src/pages/App.tsx",
    "file:///abs/repo/web/tests/sample.ts",
    "FILE:///abs/repo/web/fixtures/preview.tsx",
    "FiLe:/abs/repo/web/src/pages/App.tsx",
    "file:../shared/types.ts",
    "file:\\abs\\repo\\web\\src\\shared\\types.ts",
    "C:\\abs\\repo\\web\\tests\\sample.ts",
    "D:/abs/repo/web/fixtures/preview.tsx",
    "e:/abs/repo/web/src/shared/types.ts",
    "\\\\abs\\repo\\web\\tests\\sample.ts",
    "\\src\\.\\shared\\types.ts",
    "/assets/sample.png?url",
    "/",
    "/src",
    "/src/shared",
    "/src/styles.css",
    "/src/shared/../",
    "../../../outside.ts",
    "../../assets/sample.png",
    "../../src/../data/input.json",
    "/other/../@fs//abs/repo/web/tests/sample.ts",
    "///abs//repo/web/./tests/sample.ts",
    "/src/../../abs/repo/web/src/shared/types.ts",
  ])("rejects filesystem or non-src local path %s in every import form", (path) => {
    for (const importer of ["src/shared/value.ts", "src/pages/App.tsx", "src/main.tsx"]) {
      for (const form of forms) {
        expect(boundaryViolations(importer, form(path))).toHaveLength(1);
      }
    }
  });

  it.each([
    "/src/./shared/types.ts",
    "/src/shared/../shared/types.ts?raw#schema",
    "//src//shared///types.ts",
    "/src/pages/../shared/types.ts",
    "/src\\.\\shared\\types.ts",
    "..\\shared\\types.ts",
    "../shared/types.ts",
    "../styles.css",
    "/nested/../src/./shared/types.ts",
    "/src/assets/sample.png?url",
    "typescript",
    "@scope/package",
    "react",
    "@react-three/fiber",
    "three/examples/jsm/loaders/GLTFLoader.js",
  ])("allows legal normalized or external path %s in every import form", (path) => {
    for (const form of forms) {
      expect(boundaryViolations("src/shared/value.ts", form(path))).toEqual([]);
    }
  });

  it("reports web-relative canonical targets after slash and dot normalization", () => {
    expect(boundaryViolations("src/shared/value.ts", forms[2]!("//src//shared/../pages/./App.tsx?raw#hash")))
      .toEqual(["src/shared/value.ts -> //src//shared/../pages/./App.tsx?raw#hash (src/pages/App.tsx)"]);
    expect(boundaryViolations("src\\shared\\value.ts", forms[0]!("..\\pages\\App.tsx")))
      .toEqual(["src\\shared\\value.ts -> ..\\pages\\App.tsx (src/pages/App.tsx)"]);
  });

  it("ignores comments, ordinary strings and external modules", () => {
    const source = '// import("../pages/App")\nconst text = "import(../pages/App)"; import ts from "typescript";';
    expect(moduleSpecifiers(source)).toEqual(["typescript"]);
    expect(boundaryViolations("src/shared/value.ts", source)).toEqual([]);
  });
});
