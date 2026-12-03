/** Full override documents are edited independently from immutable facts. */
import type { OverrideEdit, Timeline } from "../../shared/types";
import { decodeOverrides, DirectorError } from "./contracts";
import type { DirectorSnapshot } from "./model";
import { retainCandidate } from "./documents";

function target(state: DirectorSnapshot, edit: OverrideEdit): void {
  const event = state.events.find((event) => event.seq === edit.event_seq);
  if (!event) throw new DirectorError("请选择现有事件");
  if (edit.op === "set_think_ms" && event.type !== "TurnStarted")
    throw new DirectorError("思考时长仅可编辑回合开始事件");
  if (edit.op === "set_taunt" && event.type !== "ActionPlayed")
    throw new DirectorError("台词仅可编辑出牌事件");
}

export function appendEdit(
  state: DirectorSnapshot,
  edit: OverrideEdit,
): Partial<DirectorSnapshot> {
  if (
    !state.editable ||
    !state.documentKnown ||
    !state.draft ||
    state.saving ||
    state.publicationBarrier
  )
    throw new DirectorError("请先载入完整覆盖文件");
  target(state, edit);
  const document = decodeOverrides({
    ...state.draft,
    edits: [...state.draft.edits, edit],
  });
  return {
    draft: document,
    retainedCandidate: retainCandidate(document),
    dirty: true,
    error: "",
    notice: "编辑已加入草稿，保存后重编译预览",
  };
}

export function importOverride(
  state: DirectorSnapshot,
  text: string,
): Partial<DirectorSnapshot> {
  if (!state.timeline || state.saving || state.publication)
    throw new DirectorError("请先载入对局并核查发布状态");
  const document = decodeOverrides(JSON.parse(text));
  if (![state.timeline.rev, state.timeline.rev - 1].includes(document.base_rev))
    throw new DirectorError("覆盖文件版本不匹配");
  document.edits.forEach((edit) => target(state, edit));
  const draft = { ...document, base_rev: state.timeline.rev };
  return {
    draft,
    retainedCandidate: retainCandidate(draft),
    editable: !state.publicationBarrier,
    documentKnown: true,
    dirty: true,
    error: "",
    notice: "完整覆盖文件已载入草稿，请核对后保存",
  };
}

export function removeEdit(
  state: DirectorSnapshot,
  index: number,
): Partial<DirectorSnapshot> {
  if (!state.draft || state.saving || !state.editable || state.publicationBarrier)
    return {};
  const draft = {
    ...state.draft,
    edits: state.draft.edits.filter((_, position) => position !== index),
  };
  return {
    draft,
    retainedCandidate: retainCandidate(draft),
    dirty: true,
    notice: "",
    error: "",
  };
}

export function draftAfterReload(
  state: DirectorSnapshot,
  timeline: Timeline,
): Partial<DirectorSnapshot> {
  const own = state.savedFile;
  if (own && own.base_rev + 1 === timeline.rev)
    return {
      draft: { ...own, base_rev: timeline.rev },
      editable: true,
      documentKnown: true,
      dirty: false,
      notice: "已重新载入本页发布覆盖",
    };
  return {
    editable: false,
    documentKnown: false,
    dirty: false,
    draft: { base_rev: timeline.rev, edits: [] },
    savedFile: null,
    notice: "版本已更新，请导入完整覆盖文件后继续编辑",
  };
}
