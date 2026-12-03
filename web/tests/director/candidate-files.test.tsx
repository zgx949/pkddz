import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { candidate, candidateSetup, envelope } from "./candidate-test-support";
import { EditPanel } from "../../src/director/editor/EditPanel";
import { sample } from "./test-support";

function blobText(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsText(blob);
  });
}
describe("candidate and publication document controls have different provenance", () => {
  it("exports the old-base seven and original six while current-file export remains disabled", async () => {
    const h = await candidateSetup("uncertain");
    const blobs: Blob[] = [];
    const create = vi.fn((blob: Blob) => { blobs.push(blob); return "blob:local-test"; });
    const originalCreate = Object.getOwnPropertyDescriptor(URL, "createObjectURL");
    const originalRevoke = Object.getOwnPropertyDescriptor(URL, "revokeObjectURL");
    Object.defineProperty(URL, "createObjectURL", { configurable: true, value: create });
    Object.defineProperty(URL, "revokeObjectURL", { configurable: true, value: vi.fn() });
    const downloads: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      downloads.push(this.download);
    });
    const view = () => <EditPanel controller={h.controller} state={h.controller.snapshot()}
      selectedEvent={4} selectEvent={vi.fn()} />;
    try {
      h.timelines.set(sample.timeline.game_id, envelope(3)); await h.controller.reload();
      const mounted = render(view());
      const editor = within(screen.getByRole("region", { name: "演出编辑" }));
      fireEvent.click(editor.getByText("载入 / 查看完整覆盖文件"));
      const currentExport = editor.getByRole("button", { name: "导出覆盖文件" }) as HTMLButtonElement;
      const currentView = editor.getByRole("button", { name: "查看当前覆盖 JSON" }) as HTMLButtonElement;
      expect(currentExport.disabled && currentView.disabled).toBe(true);
      currentExport.click(); currentView.click();
      expect(create).not.toHaveBeenCalled();
      expect((editor.getByLabelText("覆盖文件 JSON") as HTMLTextAreaElement).value).toBe("");
      fireEvent.click(editor.getByRole("button", { name: "导出保留候选文件" }));
      fireEvent.click(editor.getByRole("button", { name: "导出原请求文件" }));
      expect(JSON.parse(await blobText(blobs[0]!))).toEqual(candidate);
      expect(JSON.parse(await blobText(blobs[1]!))).toEqual(sample.document);
      expect(downloads).toEqual([
        `${sample.timeline.game_id}.candidate.base-2.overrides.json`,
        `${sample.timeline.game_id}.original.base-1.overrides.json`,
      ]);
      await act(async () => {
        fireEvent.click(editor.getByRole("button", { name: /核对后以当前 rev 3/ }));
      });
      mounted.rerender(view());
      expect(h.controller.snapshot().draft).toEqual({ ...candidate, base_rev: 3 });
      expect(h.controller.snapshot().retainedCandidate).toEqual(candidate);
      expect((editor.getByRole("button", { name: "保存覆盖并重新载入" }) as HTMLButtonElement).disabled).toBe(true);
      await h.controller.save(); expect(h.adapter.save).toHaveBeenCalledTimes(1);
    } finally {
      h.controller.dispose();
      if (originalCreate) Object.defineProperty(URL, "createObjectURL", originalCreate);
      else Reflect.deleteProperty(URL, "createObjectURL");
      if (originalRevoke) Object.defineProperty(URL, "revokeObjectURL", originalRevoke);
      else Reflect.deleteProperty(URL, "revokeObjectURL");
    }
  });
});
