/** Additive root routing coverage retains all existing professional route tests. */
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { App } from "../../src/pages/App";

vi.mock("../../src/pages/ArenaPage", () => ({ ArenaPage: () => <h1>极简对局首页</h1> }));
describe("Arena root entry", () => {
  it("routes only / to Arena and assigns its Chinese document title", () => {
    window.history.replaceState(null, "", "/");
    render(<App />);
    expect(screen.getByRole("heading", { name: "极简对局首页" })).toBeDefined();
    expect(document.title).toBe("PKDDZ · AI 斗地主擂台");
  });
});
