/** Read-only query mode never loads credentials, controls or write operations. */
import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createArenaApi } from "../../src/api/arena/api";
import { ArenaPage } from "../../src/pages/ArenaPage";
import { ArenaStageView } from "../../src/pages/ArenaStageView";
import { ArenaError } from "../../src/arena/session/decode";
import { deferred, fakeApi, json, live, settled } from "./test-support";
import type { ArenaLive } from "../../src/arena/session/types";

vi.mock("../../src/stage/render/SceneBackground", () => ({ SceneBackground: () => null }));
beforeEach(() => vi.useFakeTimers());
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  window.history.replaceState(null, "", "/");
});
async function ready() {
  await act(async () => {
    await settled();
  });
}

describe("standalone Arena large screen", () => {
  it.each([
    "",
    "?arena=stage",
    "?game=../x",
    "?game=x%2Fy",
    "?game=x%0A",
    "?game=x&game=y",
  ])("rejects missing or illegal IDs without any request: %s", async (search) => {
    const api = fakeApi();
    const view = render(<ArenaStageView search={search} api={api} />);
    await ready();
    expect(screen.getByText(/未指定有效对局/)).toBeDefined();
    expect(api.live).not.toHaveBeenCalled();
    expect(api.status).not.toHaveBeenCalled();
    expect(
      view.container.querySelectorAll("button,input,select,a,nav,[role=button]"),
    ).toHaveLength(4);
    expect(screen.getByRole("button", { name: "开启声音" })).toBeDefined();
    expect(screen.getByRole("button", { name: "内心弹幕：开" })).toBeDefined();
    expect(screen.getByRole("checkbox", { name: "背景音乐" })).toBeDefined();
    expect(screen.getByRole("slider", { name: "音乐音量" })).toBeDefined();
  });
  it("dispatches query mode with relative GET only and no controls", async () => {
    const fetcher = vi.fn<typeof fetch>(async () => json(live()));
    window.history.replaceState(null, "", "/?arena=stage&game=t30_bot_public");
    const view = render(<ArenaPage api={createArenaApi(fetcher)} />);
    await ready();
    expect(screen.getByRole("main").getAttribute("aria-label")).toBe("Arena 只读大屏");
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(fetcher.mock.calls[0]?.[0]).toBe("/api/arena/games/t30_bot_public/live");
    expect(fetcher.mock.calls[0]?.[1]?.method).toBe("GET");
    expect(
      view.container.querySelectorAll("button,input,select,a,nav,textarea"),
    ).toHaveLength(4);
    expect(screen.getByRole("button", { name: "开启声音" })).toBeDefined();
    expect(screen.getByRole("button", { name: "内心弹幕：开" })).toBeDefined();
    expect(screen.getByRole("checkbox", { name: "背景音乐" })).toBeDefined();
    expect(screen.getByRole("slider", { name: "音乐音量" })).toBeDefined();
    await act(() => vi.advanceTimersByTimeAsync(1000));
    expect(fetcher.mock.calls.every((call) => call[1]?.method === "GET")).toBe(true);
  });
  it("refreshes same-rev facts and same-seq metrics", async () => {
    const api = fakeApi();
    vi.mocked(api.live)
      .mockResolvedValueOnce(live())
      .mockResolvedValueOnce(live("5", { calls: 4 }))
      .mockResolvedValue(live("5", { calls: 8 }));
    render(<ArenaStageView search="?game=t30_bot_public" api={api} />);
    await ready();
    expect(screen.getByText(/地主正在思考/)).toBeDefined();
    await act(() => vi.advanceTimersByTimeAsync(500));
    expect(screen.getByText(/模型调用 4 次/)).toBeDefined();
    expect(screen.getByLabelText("本手待压制牌").textContent).toContain("单张");
    await act(() => vi.advanceTimersByTimeAsync(500));
    expect(screen.getByText(/模型调用 8 次/)).toBeDefined();
    expect(api.create).not.toHaveBeenCalled();
    expect(api.control).not.toHaveBeenCalled();
    expect(api.status).not.toHaveBeenCalled();
  });
  it.each(["stopped", "finished"] as const)(
    "shows %s truthfully and retains replay",
    async (state) => {
      const api = fakeApi();
      vi.mocked(api.live).mockResolvedValue(
        live("5", {
          status: state,
          thinking_seat: null,
        }),
      );
      const view = render(<ArenaStageView search="?game=t30_bot_public" api={api} />);
      await ready();
      const expected = { stopped: "已手动停止", finished: "本局已结束" };
      expect(screen.getByText(expected[state])).toBeDefined();
      expect(view.container.querySelectorAll(".stage-seat")).toHaveLength(3);
      expect(api.create).not.toHaveBeenCalled();
    },
  );
  it.each([404, 503])(
    "shows read-only HTTP %i errors without faking a connected model",
    async (code) => {
      const api = fakeApi();
      vi.mocked(api.live).mockRejectedValue(new ArenaError("服务暂不可用", code));
      render(<ArenaStageView search="?game=t30_bot_public" api={api} />);
      await ready();
      expect(screen.getByText(/暂未获取到该对局信息|服务暂不可用/)).toBeDefined();
      expect(screen.queryByText(/正在思考/)).toBeNull();
      expect(api.create).not.toHaveBeenCalled();
    },
  );
  it("cancels reads and late completions on unmount", async () => {
    const api = fakeApi();
    const pending = deferred<ArenaLive>();
    vi.mocked(api.live).mockReturnValue(pending.promise);
    const view = render(<ArenaStageView search="?game=t30_bot_public" api={api} />);
    const signal = vi.mocked(api.live).mock.calls[0]![1];
    view.unmount();
    expect(signal.aborted).toBe(true);
    pending.resolve(live());
    await ready();
    await act(() => vi.advanceTimersByTimeAsync(2000));
    expect(api.live).toHaveBeenCalledTimes(1);
    expect(vi.getTimerCount()).toBe(0);
  });
});
