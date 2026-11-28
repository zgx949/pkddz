/** Explicit read-only recovery after a PUT whose outcome is not established. */
import type { Timeline } from "../shared/types";
import type { DirectorSnapshot } from "./model";
import { draftAfterReload } from "./draft";

export function canPublish(state: DirectorSnapshot): boolean {
  return (
    state.documentKnown &&
    state.editable &&
    state.dirty &&
    !state.saving &&
    !state.busy &&
    !state.publication
  );
}

export function documentAfterRead(
  state: DirectorSnapshot,
  timeline: Timeline,
): Partial<DirectorSnapshot> {
  const pending = state.publication;
  if (!pending) {
    if (state.timeline?.rev !== timeline.rev)
      return draftAfterReload(state, timeline);
    return {};
  }
  const document = pending.document;
  if (timeline.rev === document.base_rev)
    return {
      publication: null,
      recoveryFile: null,
      documentKnown: true,
      editable: true,
      draft: { ...document, base_rev: timeline.rev },
      dirty: true,
      notice: "已核对当前仍为原版本；保留完整草稿，可再次显式保存",
    };
  if (timeline.rev === pending.confirmedRev)
    return {
      publication: null,
      recoveryFile: null,
      documentKnown: true,
      editable: true,
      savedFile: document,
      draft: { ...document, base_rev: timeline.rev },
      dirty: false,
      notice: "已重新载入本页发布覆盖",
    };
  return {
    publication: null,
    recoveryFile: document,
    documentKnown: false,
    editable: false,
    draft: { base_rev: timeline.rev, edits: [] },
    savedFile: null,
    dirty: false,
    notice: "已取得当前版本；完整现有覆盖仍未知，保留原草稿供显式导入核对",
  };
}
