import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ShowmatchStageView } from "../../src/pages/ShowmatchStageView";
import { api, live } from "./test-support";
vi.mock("../../src/stage/render/SceneBackground", () => ({ SceneBackground: () => null }));
afterEach(() => vi.unstubAllGlobals());
it("only reads the selected live endpoint and has zero AudioContext IO", async () => {
  const context = vi.fn(); vi.stubGlobal("AudioContext", context);
  const service = api();
  const game = live().game_id;
  const result = render(<ShowmatchStageView api={service} search={`?game=${game}`} />);
  await waitFor(() => expect(service.live).toHaveBeenCalledOnce());
  expect(service.status).not.toHaveBeenCalled();
  expect(service.config).not.toHaveBeenCalled();
  expect(service.create).not.toHaveBeenCalled();
  expect(service.control).not.toHaveBeenCalled();
  expect(context).not.toHaveBeenCalled();
  expect(screen.queryByText("开启声音")).not.toBeNull();
  result.unmount();
});
it.each(["", "?game=one&game=two", "?game=../archive", "?game=a%2Fb"])(
  "does not request invalid/duplicate game: %s", (search) => {
    const service = api(); render(<ShowmatchStageView api={service} search={search} />);
    expect(service.live).not.toHaveBeenCalled();
    expect(screen.getByText(/未指定有效对局/)).toBeTruthy();
  });
