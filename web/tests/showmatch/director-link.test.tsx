import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ShowmatchPage } from "../../src/pages/ShowmatchPage";
import { api, receipt, settled } from "./test-support";

vi.mock("../../src/stage/render/SceneBackground", () => ({ SceneBackground: () => null }));
afterEach(() => { vi.useRealTimers(); window.history.replaceState(null, "", "/"); });
it("carries the current happy-call-rob game into director monitoring", async () => {
  vi.useFakeTimers();
  const service = api();
  render(<ShowmatchPage api={service} />);
  await act(async () => settled());
  fireEvent.click(screen.getByRole("button", { name: "开始新一局" }));
  await act(async () => settled());
  expect(screen.getByRole("link", { name: /导演台/ }).getAttribute("href")).toBe(
    `/director?game_id=${encodeURIComponent(receipt().game_id)}`,
  );
});
