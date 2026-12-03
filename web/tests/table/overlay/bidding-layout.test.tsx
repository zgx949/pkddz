// @vitest-environment node
import { readFileSync } from "node:fs";
import { expect, it } from "vitest";
type Rect = [number, number, number, number];
const BUBBLES: Rect[] = [
  [120, 626, 440, 702], [1480, 626, 1800, 702], [760, 686, 1160, 750],
];
const RESERVED: Rect[] = [
  [490, 296, 1430, 620], [0, 124, 1920, 166], [540, 774, 1380, 830],
  [54, 360, 472, 606], [1448, 360, 1866, 606], [390, 838, 1530, 1023],
  [486, 428, 568, 518], [1352, 428, 1434, 518], [290, 873, 372, 963],
  [1632, 118, 1882, 290],
];
function intersects(a: Rect, b: Rect) {
  return a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1];
}
it.each([1920, 1440, 1024])("keeps painted bubbles separate at width %s", (width) => {
  const scale = width / 1920;
  for (const bubble of BUBBLES) {
    const scaled = bubble.map((value) => value * scale) as Rect;
    expect(RESERVED.every((rect) => !intersects(scaled,
      rect.map((value) => value * scale) as Rect))).toBe(true);
  }
});
it("pins CSS geometry, including the full tail and multiplier safe zone", () => {
  const css = readFileSync("src/table/bidding/bidding.css", "utf8");
  expect(css).toContain("left: 120px");
  expect(css).toContain("top: 626px");
  expect(css).toContain("bottom: -12px");
  expect(css).toContain("left: 1480px");
  expect(css).toContain("left: 760px; top: 686px");
  const multiplier: Rect = [490, 48, 700, 108];
  expect(RESERVED.every((rect) => !intersects(multiplier, rect))).toBe(true);
});
