/** Structured-clone input must contain only finite, own JSON data, without coercion. */
function dataChildren(value: object): unknown[] | null {
  const array = Array.isArray(value);
  const prototype = Object.getPrototypeOf(value);
  if (array && prototype !== Array.prototype) return null;
  if (!array && prototype !== null && prototype !== Object.prototype) return null;
  const keys = Reflect.ownKeys(value);
  if (array && keys.length !== value.length + 1) return null;
  const children: unknown[] = [];
  for (const key of keys) {
    if (array && key === "length") continue;
    if (typeof key !== "string") return null;
    const descriptor = Object.getOwnPropertyDescriptor(value, key);
    if (!descriptor?.enumerable || !("value" in descriptor)) return null;
    if (array && (!/^(0|[1-9][0-9]*)$/.test(key)
      || Number(key) >= value.length)) return null;
    children.push(descriptor.value);
  }
  return children;
}

function visit(value: unknown, ancestors: Set<object>): boolean {
  if (value === null || typeof value === "string" || typeof value === "boolean") return true;
  if (typeof value === "number") return Number.isFinite(value);
  if (typeof value !== "object" || ancestors.has(value)) return false;
  const children = dataChildren(value);
  if (children === null) return false;
  ancestors.add(value);
  const valid = children.every((child) => visit(child, ancestors));
  ancestors.delete(value);
  return valid;
}

/** No stringify/toJSON/getter calls: reject invalid objects instead of changing data. */
export function isFiniteJson(value: unknown): boolean {
  try { return visit(value, new Set()); } catch { return false; }
}
