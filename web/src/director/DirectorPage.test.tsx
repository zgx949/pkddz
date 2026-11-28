import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { StrictMode } from "react";
import { describe, expect, it, vi } from "vitest";
import { DirectorPage } from "./DirectorPage";
import { sample, TestAdapter, TestClock } from "./test-support";

async function page() {
  const adapter = new TestAdapter();
  const clock = new TestClock();
  const sink = { publish: vi.fn() };
  const view = render(
    <DirectorPage adapter={adapter} clock={clock} stageSink={sink} />,
  );
  await screen.findByRole("option", { name: /t30_bot_public/ });
  fireEvent.change(screen.getByLabelText("对局"), {
    target: { value: sample.timeline.game_id },
  });
  fireEvent.click(screen.getByRole("button", { name: "载入对局" }));
  await screen.findByText(`${sample.timeline.game_id} / rev 1`);
  return { ...view, adapter, clock, sink };
}
describe("operational director controls", () => {
  it("keeps empty state honest and only connects after explicit credential input", () => {
    render(<DirectorPage />);
    expect(screen.getByText(/尚未连接服务/)).toBeDefined();
    expect(screen.getByText("尚未载入对局")).toBeDefined();
    expect(
      (screen.getByRole("button", { name: "播放" }) as HTMLButtonElement)
        .disabled,
    ).toBe(true);
    expect((screen.getByLabelText("裁判凭证") as HTMLInputElement).type).toBe(
      "password",
    );
  });
  it("operates pause/rate/seek/final score/camera and event jump through real DOM controls", async () => {
    const { clock, adapter, unmount } = await page();
    fireEvent.click(screen.getByRole("button", { name: "播放" }));
    act(() => clock.advance(500));
    fireEvent.change(screen.getByLabelText("播放速度"), {
      target: { value: "8" },
    });
    act(() => clock.advance(100));
    expect((screen.getByLabelText("跳转毫秒") as HTMLInputElement).value).toBe(
      "1300",
    );
    fireEvent.click(screen.getByRole("button", { name: "暂停" }));
    act(() => clock.advance(500));
    expect((screen.getByLabelText("跳转毫秒") as HTMLInputElement).value).toBe(
      "1300",
    );
    fireEvent.change(screen.getByLabelText("演出位置"), {
      target: { value: "200" },
    });
    expect((screen.getByLabelText("跳转毫秒") as HTMLInputElement).value).toBe(
      "200",
    );
    fireEvent.change(screen.getByLabelText("手动镜头"), {
      target: { value: "closeup_1" },
    });
    expect(adapter.sent.at(-1)).toEqual({
      type: "camera_override",
      camera: "closeup_1",
    });
    fireEvent.change(screen.getByLabelText("手动镜头"), {
      target: { value: "auto" },
    });
    expect(adapter.sent.at(-1)).toEqual({
      type: "camera_override",
      camera: null,
    });
    fireEvent.click(screen.getByRole("button", { name: "跳到终局" }));
    expect(screen.getByText("FINISHED")).toBeDefined();
    expect(screen.getAllByText("正式积分")).toHaveLength(3);
    expect(screen.getAllByText(/token 未提供/)).toHaveLength(3);
    const history = screen.getByRole("region", { name: "事件与出牌历史" });
    fireEvent.click(
      within(history).getByText("GameCreated").closest("button")!,
    );
    expect((screen.getByLabelText("跳转毫秒") as HTMLInputElement).value).toBe(
      "0",
    );
    unmount();
    expect(adapter.closed).toBe(true);
    expect(clock.callbacks.size).toBe(0);
  });
  it(
    "edits all six operations, saves/reloads exact full file, imports it and deletes a draft edit",
    { timeout: 15000 },
    async () => {
      const { adapter } = await page();
      const editor = within(screen.getByRole("region", { name: "演出编辑" }));
      const addButton = editor.getByRole("button", { name: "加入编辑" });
      for (const edit of sample.document.edits) {
        fireEvent.change(editor.getByLabelText("目标事件"), {
          target: { value: edit.event_seq },
        });
        fireEvent.change(editor.getByLabelText("编辑类型"), {
          target: { value: edit.op },
        });
        if (edit.op === "set_taunt")
          fireEvent.change(editor.getByLabelText("演出台词"), {
            target: { value: edit.text },
          });
        if (edit.op === "add_marker")
          fireEvent.change(editor.getByLabelText("标记文字"), {
            target: { value: edit.label },
          });
        fireEvent.click(addButton);
      }
      fireEvent.click(
        editor.getByRole("button", { name: "保存覆盖并重新载入" }),
      );
      await screen.findByText("已保存并重新载入 · rev 2");
      expect(adapter.save.mock.calls[0]?.[1]).toEqual(sample.document);
      fireEvent.click(screen.getByRole("button", { name: "重新载入时间轴" }));
      await waitFor(() => expect(adapter.timeline).toHaveBeenCalledTimes(3));
      fireEvent.click(screen.getByText("载入 / 查看完整覆盖文件"));
      fireEvent.click(
        editor.getByRole("button", { name: "查看当前覆盖 JSON" }),
      );
      expect(
        JSON.parse(
          (editor.getByLabelText("覆盖文件 JSON") as HTMLTextAreaElement).value,
        ),
      ).toEqual(sample.document);
      fireEvent.click(editor.getByRole("button", { name: "载入覆盖文件草稿" }));
      await screen.findByText("完整覆盖文件已载入草稿，请核对后保存");
      fireEvent.click(editor.getByRole("button", { name: "删除编辑 1" }));
      expect(editor.queryByRole("button", { name: "删除编辑 6" })).toBeNull();
    },
  );
  it("survives StrictMode setup/cleanup and sanitizes transport errors", async () => {
    const adapter = new TestAdapter();
    adapter.tracks.mockRejectedValue(new Error("Bearer secret"));
    render(
      <StrictMode>
        <DirectorPage adapter={adapter} clock={new TestClock()} />
      </StrictMode>,
    );
    expect((await screen.findByRole("alert")).textContent).toBe(
      "请求失败，请检查连接后重试",
    );
    expect(screen.queryByText(/Bearer secret/)).toBeNull();
  });
});
