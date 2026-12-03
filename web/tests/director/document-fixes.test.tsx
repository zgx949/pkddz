import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { DirectorPage } from "../../src/pages/DirectorPage";
import { DirectorError } from "../../src/director/editor/contracts";
import { sample, TestAdapter, TestClock } from "./test-support";

async function page(rev = 2) {
  const adapter = new TestAdapter();
  if (rev === 2) adapter.current = sample.combined;
  render(
    <DirectorPage
      adapter={adapter}
      clock={new TestClock()}
      stageSink={{ publish: vi.fn() }}
    />,
  );
  await screen.findByRole("option", { name: /t30_bot_public/ });
  fireEvent.change(screen.getByLabelText("对局"), {
    target: { value: sample.timeline.game_id },
  });
  fireEvent.click(screen.getByRole("button", { name: "载入对局" }));
  await screen.findByText(`${sample.timeline.game_id} / rev ${rev}`);
  return {
    adapter,
    editor: within(screen.getByRole("region", { name: "演出编辑" })),
  };
}
describe("F4 complete document provenance in the UI", () => {
  it("does not export or display unknown current overrides, even via a programmatic click", async () => {
    const { editor } = await page();
    const button = editor.getByRole("button", {
      name: "导出覆盖文件",
    }) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    fireEvent.click(editor.getByText("载入 / 查看完整覆盖文件"));
    const view = editor.getByRole("button", {
      name: "查看当前覆盖 JSON",
    }) as HTMLButtonElement;
    expect(view.disabled).toBe(true);
    fireEvent.click(view);
    expect(
      (editor.getByLabelText("覆盖文件 JSON") as HTMLTextAreaElement).value,
    ).toBe("");
    expect(
      (
        editor.getByRole("button", {
          name: "保存覆盖并重新载入",
        }) as HTMLButtonElement
      ).disabled,
    ).toBe(true);
  });
  it("enables empty full export only after the explicit replacement action", async () => {
    const { editor } = await page();
    fireEvent.click(
      editor.getByRole("button", { name: "以空覆盖开始完整替换" }),
    );
    expect(
      (
        editor.getByRole("button", {
          name: "导出覆盖文件",
        }) as HTMLButtonElement
      ).disabled,
    ).toBe(false);
    fireEvent.click(editor.getByText("载入 / 查看完整覆盖文件"));
    fireEvent.click(editor.getByRole("button", { name: "查看当前覆盖 JSON" }));
    expect(
      JSON.parse(
        (editor.getByLabelText("覆盖文件 JSON") as HTMLTextAreaElement).value,
      ),
    ).toEqual({ base_rev: 2, edits: [] });
  });
  it("retains complete six-edit import/delete/export provenance and current base revision", async () => {
    const { editor } = await page();
    fireEvent.click(editor.getByText("载入 / 查看完整覆盖文件"));
    fireEvent.change(editor.getByLabelText("覆盖文件 JSON"), {
      target: { value: JSON.stringify(sample.document) },
    });
    fireEvent.click(editor.getByRole("button", { name: "载入覆盖文件草稿" }));
    expect(
      (
        editor.getByRole("button", {
          name: "导出覆盖文件",
        }) as HTMLButtonElement
      ).disabled,
    ).toBe(false);
    fireEvent.click(editor.getByRole("button", { name: "删除编辑 1" }));
    fireEvent.click(editor.getByRole("button", { name: "查看当前覆盖 JSON" }));
    expect(
      JSON.parse(
        (editor.getByLabelText("覆盖文件 JSON") as HTMLTextAreaElement).value,
      ),
    ).toEqual({ base_rev: 2, edits: sample.document.edits.slice(1) });
  });
  it("actually disables PUT and replacement/import controls for uncertain publication", async () => {
    const { adapter, editor } = await page(1);
    fireEvent.click(editor.getByRole("button", { name: "加入编辑" }));
    adapter.save.mockRejectedValue(
      new DirectorError("发布结果不确定：停止重试，请由本机管理员核查"),
    );
    const save = editor.getByRole("button", {
      name: "保存覆盖并重新载入",
    }) as HTMLButtonElement;
    fireEvent.click(save);
    await editor.findByText(/发布结果待核查，当前只读/);
    expect(save.disabled).toBe(true);
    fireEvent.click(save);
    expect(adapter.save).toHaveBeenCalledTimes(1);
    expect(
      editor.queryByRole("button", { name: "以空覆盖开始完整替换" }),
    ).toBeNull();
    fireEvent.click(editor.getByText("载入 / 查看完整覆盖文件"));
    expect(
      (
        editor.getByRole("button", {
          name: "载入覆盖文件草稿",
        }) as HTMLButtonElement
      ).disabled,
    ).toBe(true);
  });
});
