/** Known backup contents never stand in for the current published document. */
import type { OverrideFile } from "../../shared/types";
import type { DirectorController, DirectorSnapshot } from "../session/controller";

function download(document: OverrideFile, filename: string): void {
  const blob = new Blob([JSON.stringify(document, null, 2)], {
    type: "application/json",
  });
  const url = URL.createObjectURL(blob);
  const anchor = window.document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

function BackupFile({ document, title, filename }: {
  document: OverrideFile;
  title: string;
  filename: string;
}) {
  return (
    <div className="notice-banner">
      <details>
        <summary>{title} · base rev {document.base_rev} · {document.edits.length} 编辑</summary>
        <pre>{JSON.stringify(document, null, 2)}</pre>
      </details>
      <button onClick={() => download(document, filename)}>
        导出{title}
      </button>
    </div>
  );
}

export function RecoveryFiles({ controller, state }: {
  controller: DirectorController;
  state: DirectorSnapshot;
}) {
  const candidate = state.retainedCandidate;
  const original = state.publicationBarrier?.document ?? state.recoveryFile;
  if (!candidate && !original) return null;
  return (
    <aside aria-label="保留覆盖文件">
      <p>
        仅属本局 {state.game} 的页面内存备份，不代表当前 rev {state.timeline?.rev ?? "—"}
        的已发布文件。候选保留原 base；版本前进不会自动重设 base 或发送 PUT。
      </p>
      {candidate && <>
        <BackupFile document={candidate} title="保留候选文件"
          filename={`${state.game}.candidate.base-${candidate.base_rev}.overrides.json`} />
        <button onClick={() => controller.restoreCandidate()}
          disabled={!state.timeline || state.busy || state.saving || !!state.publication}>
          核对后以当前 rev {state.timeline?.rev ?? "—"} 载入保留候选（完整替换）
        </button>
        <p>载入只改变草稿；未知发布屏障仍需本机人工核查，不能靠导入解除。</p>
      </>}
      {original && <BackupFile document={original} title="原请求文件"
        filename={`${state.game}.original.base-${original.base_rev}.overrides.json`} />}
    </aside>
  );
}
