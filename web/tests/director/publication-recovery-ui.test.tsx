import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { DirectorController } from "../../src/director/session/controller";
import { EditPanel } from "../../src/director/editor/EditPanel";
import { DirectorError } from "../../src/director/editor/contracts";
import { sample, TestAdapter, TestClock } from "./test-support";

describe("F1 read-only recovery UI", () => {
  it("keeps the actual save disabled after old GET, same-game load and complete import", async () => {
    const adapter = new TestAdapter();
    const c = new DirectorController(new TestClock());
    const view = () => <EditPanel controller={c} state={c.snapshot()}
      selectedEvent={4} selectEvent={vi.fn()} />;
    try {
      await c.connect(adapter); await c.load(sample.timeline.game_id);
      sample.document.edits.forEach((edit) => c.add(edit));
      adapter.save.mockRejectedValue(new DirectorError("unknown", "uncertain"));
      await c.save(); await c.reload(); await c.load(sample.timeline.game_id);
      const rendered = render(view());
      const editor = within(screen.getByRole("region", { name: "演出编辑" }));
      expect(editor.getByText(/GET、切局、重连或导入均不能证明/)).toBeTruthy();
      fireEvent.click(editor.getByText(/查看原请求完整草稿/));
      expect(rendered.container.querySelector("pre")?.textContent).toBe(
        JSON.stringify(sample.document, null, 2),
      );
      const save = editor.getByRole("button", { name: "保存覆盖并重新载入" }) as HTMLButtonElement;
      expect(save.disabled).toBe(true);
      expect(editor.queryByRole("button", { name: "以空覆盖开始完整替换" })).toBeNull();
      await act(async () => {
        adapter.current = sample.combined;
        await c.reload(); c.restoreRecovery();
      });
      rendered.rerender(view());
      expect(c.snapshot().documentKnown).toBe(true);
      expect(save.disabled).toBe(true);
      expect(editor.getAllByRole("button", { name: /删除编辑/ }).every(
        (button) => (button as HTMLButtonElement).disabled,
      )).toBe(true);
      fireEvent.click(save); await c.save();
      expect(adapter.save).toHaveBeenCalledTimes(1);
      expect((editor.getByRole("group", { name: /编辑草稿/ }) as HTMLFieldSetElement).disabled).toBe(true);
    } finally { c.dispose(); }
  });
});
