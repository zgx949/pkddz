/** Compiler-only adaptations. The original runtime schema is never mutated. */

function intersectProperty(base, constraint, definitions) {
  const resolved = definitions[base.$ref?.split("/").at(-1)] ?? base;
  if (constraint.not && "const" in constraint.not && resolved.enum) {
    return {
      ...resolved,
      enum: resolved.enum.filter((value) => value !== constraint.not.const),
    };
  }
  throw new Error("Unsupported property intersection in authoritative schema");
}

function expandObjectIntersection(schema, definitions) {
  if (schema.allOf?.length !== 2) return schema;
  const [first, constraint] = schema.allOf;
  const base = definitions[first.$ref?.split("/").at(-1)];
  if (base?.type !== "object" || !constraint.properties) return schema;
  const properties = { ...base.properties };
  for (const [key, value] of Object.entries(constraint.properties)) {
    properties[key] = intersectProperty(properties[key], value, definitions);
  }
  const { allOf, ...rest } = schema;
  const { title, ...baseBody } = base;
  return { ...baseBody, ...rest, properties };
}

function requireDiscriminator(branch, tag, definitions) {
  const base = definitions[branch.$ref?.split("/").at(-1)];
  if (
    Object.keys(branch).length !== 1 ||
    base?.type !== "object" ||
    base.additionalProperties !== false ||
    !base.properties?.[tag]
  ) {
    throw new Error("Required discriminator needs a closed referenced branch");
  }
  return { ...base, required: [...new Set([...(base.required ?? []), tag])] };
}

function distributeRequiredDiscriminator(schema, definitions) {
  if (schema.allOf?.length !== 2) return schema;
  const [union, wrapper] = schema.allOf;
  const tag = union.discriminator?.propertyName;
  if (
    !tag ||
    !Array.isArray(union.oneOf) ||
    Object.keys(union).sort().join(",") !== "discriminator,oneOf" ||
    Object.keys(wrapper).sort().join(",") !== "properties,required,type" ||
    wrapper.type !== "object" ||
    wrapper.required?.length !== 1 ||
    wrapper.required[0] !== tag ||
    Object.keys(wrapper.properties ?? {}).join(",") !== tag ||
    JSON.stringify(wrapper.properties[tag]) !== '{"type":"string"}'
  ) {
    return schema;
  }
  // (A | B) & required-tag is distributed into the existing closed branches.
  // Keeping the permissive wrapper as an intersection would add an unknown index.
  const { allOf, ...rest } = schema;
  return {
    ...rest,
    oneOf: union.oneOf.map((branch) =>
      requireDiscriminator(branch, tag, definitions),
    ),
  };
}

function preserveClosedEmptyObject(schema) {
  if (
    schema.type !== "object" ||
    schema.additionalProperties !== false ||
    Object.keys(schema.properties ?? {}).length !== 0 ||
    Object.keys(schema.patternProperties ?? {}).length !== 0 ||
    (schema.required ?? []).length !== 0
  ) {
    return schema;
  }
  // Equivalent for this closed empty object: every possible string key is forbidden.
  // Boolean false compiles to never, retaining an empty record rather than TS {}.
  return { ...schema, patternProperties: { ".*": false } };
}

export function forTypeCompiler(value, definitions) {
  if (Array.isArray(value)) {
    return value.map((item) => forTypeCompiler(item, definitions));
  }
  if (value === null || typeof value !== "object") return value;
  const tagged = distributeRequiredDiscriminator(value, definitions);
  const projected = preserveClosedEmptyObject(
    expandObjectIntersection(tagged, definitions),
  );
  const { prefixItems, $schema, ...rest } = projected;
  const normalized = Object.fromEntries(
    Object.entries(rest).map(([key, item]) => [
      key,
      forTypeCompiler(item, definitions),
    ]),
  );
  // Pydantic's 2020-12 tuple syntax is adapted only for the draft-07 compiler.
  if (prefixItems) {
    normalized.additionalItems = normalized.items ?? true;
    if (normalized.maxItems === prefixItems.length)
      normalized.additionalItems = false;
    normalized.items = prefixItems.map((item) =>
      forTypeCompiler(item, definitions),
    );
  }
  return normalized;
}
