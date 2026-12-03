import { posix } from "node:path";
import ts from "typescript";

const features = [
  "pages", "arena", "showmatch", "controls", "table", "audit", "director",
  "audio", "stage", "api", "timeline",
];
const forbidden: Record<string, readonly string[]> = {
  shared: features,
  timeline: features.filter((layer) => layer !== "timeline"),
  api: ["pages", "controls", "table", "director", "stage"],
};
const lowerLayers = new Set([...features.filter((layer) => layer !== "pages"), "shared"]);

/** Parse syntax rather than matching comments, strings or import-like identifiers. */
export function moduleSpecifiers(source: string): string[] {
  const file = ts.createSourceFile("module.tsx", source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const specifiers: string[] = [];
  function visit(node: ts.Node): void {
    if ((ts.isImportDeclaration(node) || ts.isExportDeclaration(node))
      && node.moduleSpecifier && ts.isStringLiteralLike(node.moduleSpecifier)) {
      specifiers.push(node.moduleSpecifier.text);
    }
    if (ts.isCallExpression(node) && node.expression.kind === ts.SyntaxKind.ImportKeyword) {
      const argument = node.arguments[0];
      if (argument && ts.isStringLiteralLike(argument)) specifiers.push(argument.text);
    }
    ts.forEachChild(node, visit);
  }
  visit(file);
  return specifiers;
}

/** Local imports stay inside src; filesystem forms are rejected before normalization. */
export function boundaryViolations(importer: string, source: string): string[] {
  const importerPath = posix.normalize(importer.replaceAll("\\", "/")).replace(/^\/+/, "");
  const from = importerPath.split("/")[1] ?? "";
  return moduleSpecifiers(source).flatMap((specifier) => {
    if (/^file:/i.test(specifier) || /^[A-Za-z]:[\\/]/.test(specifier) || specifier.startsWith("\\")) {
      return [`${importer} -> ${specifier} (filesystem import)`];
    }
    const clean = specifier.split(/[?#]/)[0]!.replaceAll("\\", "/");
    const rootRelative = clean.startsWith("/");
    let target: string;
    if (clean.startsWith(".")) target = posix.normalize(posix.join(posix.dirname(importerPath), clean));
    else if (rootRelative) target = posix.normalize(clean).slice(1);
    else return [];
    const [root, to, leaf] = target.split("/");
    const outsideSource = root !== "src" || (rootRelative && !leaf);
    const forbiddenLayer = root === "src" && to !== undefined
      && (forbidden[from]?.includes(to) || (lowerLayers.has(from) && to === "pages"));
    return outsideSource || forbiddenLayer ? [`${importer} -> ${specifier} (${target})`] : [];
  });
}
