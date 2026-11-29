/** Resource identifiers are not credentials; reject path syntax before any request. */
export function isGameId(value: unknown): value is string {
  return typeof value === "string" && /^[\w-]+$/.test(value);
}
export function stageGame(search: string): string | null {
  const values = new URLSearchParams(search).getAll("game");
  const game = values[0];
  if (values.length !== 1 || !isGameId(game)) return null;
  return game;
}
