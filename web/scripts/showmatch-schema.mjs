/** Approved publication profile. Legacy definitions are never overwritten. */
function publishedName(name) {
  if (name.startsWith("Showmatch")) return name;
  return `Showmatch${name}`;
}

function references(value, collect) {
  if (!value || typeof value !== "object") return;
  if (value.$ref) collect(value.$ref.replace("#/$defs/", ""));
  Object.values(value).forEach((child) => references(child, collect));
}

function rewrite(value) {
  if (Array.isArray(value)) return value.map(rewrite);
  if (!value || typeof value !== "object") return value;
  const output = Object.fromEntries(Object.entries(value).map(([key, item]) =>
    [key, rewrite(item)]));
  delete output.title;
  if (output.$ref) {
    const name = output.$ref.replace("#/$defs/", "");
    if (name !== "Timeline" && name !== "JsonValue")
      output.$ref = `#/$defs/${publishedName(name)}`;
  }
  if (output.properties) {
    const tags = ["format", "mode_id", "kind", "stream"];
    const required = new Set(output.required ?? []);
    tags.filter((tag) => Object.hasOwn(output.properties, tag))
      .forEach((tag) => required.add(tag));
    output.required = [...required].sort();
  }
  return output;
}

function bidClips(definitions, add) {
  const clip = definitions.ShowmatchBidClip;
  for (const [suffix, track, payload] of [
    ["Overlay", "bid.overlay", "ShowmatchBidOverlay"],
    ["Action", "bid.action", "ShowmatchBidAction"],
  ]) {
    const name = `ShowmatchBid${suffix}Clip`;
    add(name, { ...clip, title: name, properties: {
      ...clip.properties, track: { const: track, type: "string" },
      payload: { $ref: `#/$defs/${payload}` },
    } });
  }
  // This approved narrowing encodes the actual S2 model_validator relation.
  definitions.ShowmatchBidClip = { title: "ShowmatchBidClip", anyOf: [
    { $ref: "#/$defs/ShowmatchBidOverlayClip" },
    { $ref: "#/$defs/ShowmatchBidActionClip" },
  ] };
}

/** Reachable-only import discards the broad Python Timeline/Clip subtree. */
export function addShowmatchRoots(roots, definitions, add) {
  for (const [name, schema] of Object.entries(roots)) {
    const { $defs = {}, ...root } = schema;
    const visited = new Set(["Timeline", "JsonValue"]);
    const visit = (key) => {
      if (visited.has(key)) return;
      visited.add(key);
      if (!$defs[key]) throw new Error(`Unknown showmatch reference: ${key}`);
      references($defs[key], visit);
      let body = rewrite($defs[key]);
      if (key === "PhysicalSeat") body = { ...body, enum: [0, 1, 2] };
      add(publishedName(key), { ...body, title: publishedName(key) });
    };
    references(root, visit);
    add(name, { ...rewrite(root), title: name });
  }
  bidClips(definitions, add);
  add("ShowmatchServiceStatus", {
    title: "ShowmatchServiceStatus", type: "object", additionalProperties: false,
    required: ["enabled", "active"], properties: {
      enabled: { const: true, type: "boolean" },
      active: { anyOf: [
        { $ref: "#/$defs/ShowmatchStatus" }, { type: "null" },
      ] },
    },
  });
  return [...Object.keys(roots), "ShowmatchServiceStatus"];
}

/** Samples are model_dump values, never hand-written domain replacements. */
export function showmatchFixtures(samples) {
  const types = {
    initial: "ShowmatchTimeline", locked: "ShowmatchTimeline",
    prepared: "ShowmatchTimeline", stopped: "ShowmatchTimeline",
    timeline: "ShowmatchTimeline", live: "ShowmatchLive", status: "ShowmatchStatus",
    service: "ShowmatchServiceStatus", empty_service: "ShowmatchServiceStatus",
  };
  const imports = [...new Set(Object.values(types))].join(", ");
  const values = Object.entries(types).map(([key, type]) =>
    `export const showmatch_${key} = ${JSON.stringify(samples[key], null, 2)}`
    + ` satisfies ${type};\n`);
  return `\nimport type { ${imports} } from "./types";\n\n` + values.join("\n");
}
