/** Source names stay accessible; pattern labels and card flight remain separate. */
import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { evaluate } from "../../../src/timeline/evaluate";
import { StageOverlay } from "../../../src/table/overlay/StageOverlay";
import { sample } from "./test-support";

describe("bounded last-move source names", () => {
  it.each(["model-" + "Z".repeat(300), "中文连续长模型名称".repeat(80)])(
    "keeps full %s in an accessible name box with a separate pattern", (name) => {
      const timeline = structuredClone(sample("base").timeline);
      timeline.seats[0]!.display_name = "A";
      const props = { state: evaluate(timeline, 850), seats: timeline.seats,
        durationMs: timeline.duration_ms, playing: false };
      const display = render(<StageOverlay {...props} />);
      const flight = display.container.querySelector(".hud-last-move > div")!;
      const before = flight.getAttribute("style");
      timeline.seats[0]!.display_name = name;
      display.rerender(<StageOverlay {...props} />);
      const owner = display.container.querySelector(".hud-move-name");
      expect(owner?.textContent).toBe(name);
      expect(owner?.getAttribute("title")).toBe(name);
      expect(display.container.querySelector(".hud-move-pattern")?.textContent)
        .toBe("· 单张");
      expect(flight.getAttribute("style")).toBe(before);
      expect(display.container.querySelectorAll(".hud-last-move .hud-card"))
        .toHaveLength(1);
    },
  );
});
