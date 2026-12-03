import { render } from "@testing-library/react";
import { expect, it } from "vitest";
import { Cards } from "../../../src/table/cards/Cards";
import { HAND_AREA, handFan } from "../../../src/table/cards/hand-fan";
it.each([1, 3, 5, 10, 17, 20])("centers %s cards inside portrait safety zones and retains selected-card lift", (count) => {
  const text = "DX2222AAAAKKKKQQQQJJJJ".slice(0, count);
  const fan = handFan(count);
  expect(fan.left + fan.width / 2).toBe(960);
  expect(fan.left).toBeGreaterThanOrEqual(330);
  expect(fan.left + fan.width).toBeLessThanOrEqual(1590);
  expect(fan.step).toBeLessThan(HAND_AREA.cardWidth);
  if (count <= 10) expect(fan.step / HAND_AREA.cardWidth).toBeCloseTo(.603, 2);
  const { container } = render(<Cards text={text} selection={{ seat: 0, text: text[0]!, at: 0, duration: 450 } as never} />);
  expect(container.querySelectorAll(".hud-card")).toHaveLength(count);
  expect(container.querySelectorAll('[data-selected="true"]')).toHaveLength(1);
  expect(container.querySelector<HTMLElement>(".hud-cards")?.style.getPropertyValue("--hand-step")).toBe(`${fan.step}px`);
});
