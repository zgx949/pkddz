import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { App } from "../../src/pages/App";
import { parseStageMode } from "../../src/pages/StagePage";

function visit(path: string) {
  window.history.replaceState(null, "", path);
  return render(<App />);
}

describe("separate director and stage routes", () => {
  it("shows navigation and truthful unloaded state on the director", () => {
    visit("/director");
    expect(screen.getByRole("heading", { level: 1 }).textContent).toContain(
      "每一手",
    );
    expect(screen.getByRole("navigation", { name: "主导航" })).toBeDefined();
    expect(screen.getByText("尚未连接服务")).toBeDefined();
    expect(screen.getByText("尚未载入对局")).toBeDefined();
    expect(
      screen.getByRole("link", { name: /打开舞台/ }).getAttribute("href"),
    ).toBe("/stage");
  });

  it.each(["/stage", "/stage?render=1"])(
    "keeps %s entirely free of controls",
    (path) => {
      const { container } = visit(path);
      expect(screen.getByRole("main").getAttribute("data-mode")).toBe(
        path.includes("render=1") ? "render" : "preview",
      );
      expect(screen.getByText("等待载入演出时间轴")).toBeDefined();
      expect(
        container.querySelectorAll(
          "button,a,input,select,textarea,[role=button],nav",
        ),
      ).toHaveLength(0);
      expect(container.querySelectorAll(".director-shell")).toHaveLength(0);
    },
  );

  it("scales the logical 1920 × 1080 canvas without changing its ratio", () => {
    visit("/stage");
    const canvas = screen.getByRole("region", { name: "1920 × 1080 舞台画布" });
    const surface = canvas.closest("svg");
    expect(surface?.getAttribute("viewBox")).toBe("0 0 1920 1080");
    expect(surface?.getAttribute("preserveAspectRatio")).toBe("xMidYMid meet");
    expect(canvas.parentElement?.getAttribute("width")).toBe("1920");
    expect(canvas.parentElement?.getAttribute("height")).toBe("1080");
  });

  it.each(["", "?render=0", "?render=true", "?other=1"])(
    "does not infer render mode from %s",
    (search) => {
      expect(parseStageMode(search)).toBe("preview");
    },
  );

  it("provides a useful unknown-route fallback", () => {
    visit("/missing");
    expect(
      screen.getByRole("link", { name: "返回导演工作台" }).getAttribute("href"),
    ).toBe("/director");
  });
});
