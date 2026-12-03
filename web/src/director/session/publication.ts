/** Per-game PUT termination is independent of selection and document ownership. */
import type { OverrideFile, Timeline } from "../../shared/types";
import { draftAfterReload } from "../editor/draft";
import { sameDocument } from "../editor/documents";
import { freeze, type DirectorSnapshot, type PublicationBarrier } from "../editor/model";

export function canPublish(state: DirectorSnapshot): boolean {
  return (
    state.documentKnown &&
    state.editable &&
    state.dirty &&
    !state.saving &&
    !state.busy &&
    !state.publication &&
    !state.publicationBarrier
  );
}

/** Lives for the director instance, including disconnects and selection changes. */
export class PublicationLedger {
  private entries = new Map<string, PublicationBarrier>();
  private next = 0;
  get(game: string): PublicationBarrier | null {
    return this.entries.get(game) ?? null;
  }
  start(
    game: string,
    selection: number,
    document: OverrideFile,
  ): PublicationBarrier {
    const attempt: PublicationBarrier = freeze({
      id: ++this.next,
      game,
      selection,
      document: structuredClone(document),
      confirmedRev: null,
      phase: "sending",
    });
    this.entries.set(game, attempt);
    return attempt;
  }
  private matches(attempt: PublicationBarrier): boolean {
    const current = this.get(attempt.game);
    return current?.id === attempt.id && current.selection === attempt.selection;
  }
  acknowledge(attempt: PublicationBarrier, confirmedRev: number): void {
    if (this.matches(attempt))
      this.entries.set(
        attempt.game,
        freeze({ ...attempt, confirmedRev, phase: "acknowledged" }),
      );
  }
  failed(attempt: PublicationBarrier, uncertain: boolean): void {
    if (!this.matches(attempt) || this.get(attempt.game)?.confirmedRev !== null)
      return;
    if (uncertain)
      this.entries.set(attempt.game, freeze({ ...attempt, phase: "uncertain" }));
    else this.entries.delete(attempt.game);
  }
  project(game: string): Partial<DirectorSnapshot> {
    const barrier = this.get(game);
    return {
      publicationBarrier: barrier,
      publication: barrier && {
        document: barrier.document,
        confirmedRev: barrier.confirmedRev,
      },
      ...(barrier ? { editable: false, recoveryFile: barrier.document } : {}),
    };
  }
  afterRead(
    state: DirectorSnapshot,
    timeline: Timeline,
    selection: number,
  ): Partial<DirectorSnapshot> {
    const pending = this.get(timeline.game_id);
    if (!pending) {
      if (!state.timeline)
        return {
          draft: { base_rev: timeline.rev, edits: [] },
          documentKnown: timeline.rev === 1,
          editable: timeline.rev === 1,
        };
      return state.timeline.rev !== timeline.rev
        ? draftAfterReload(state, timeline) : {};
    }
    if (pending.confirmedRev !== null && timeline.rev >= pending.confirmedRev)
      return this.reconciled(state, pending, timeline, selection);
    return this.unresolved(state, timeline, pending);
  }
  private unresolved(
    state: DirectorSnapshot,
    timeline: Timeline,
    pending: PublicationBarrier,
  ): Partial<DirectorSnapshot> {
    // A GET, including the old base or a newer rev, says nothing about PUT termination.
    const newer = timeline.rev > pending.document.base_rev;
    return {
      publicationBarrier: pending,
      publication: newer
        ? null : { document: pending.document, confirmedRev: null },
      recoveryFile: pending.document,
      editable: false,
      ...(!state.timeline || state.timeline.rev !== timeline.rev
        ? {
            draft: { base_rev: timeline.rev, edits: [] },
            documentKnown: false,
            dirty: false,
            savedFile: null,
          } : {}),
      notice: "原 PUT 终态未知；GET 和导入均不能解锁。保留原稿，请由本机管理员人工核查；本页保持只读",
    };
  }
  private reconciled(
    state: DirectorSnapshot,
    pending: PublicationBarrier,
    timeline: Timeline,
    selection: number,
  ): Partial<DirectorSnapshot> {
    this.entries.delete(pending.game);
    const own = selection === pending.selection &&
      timeline.rev === pending.confirmedRev;
    if (!own && state.documentKnown && state.dirty &&
      state.timeline?.rev === timeline.rev && state.draft?.base_rev === timeline.rev)
      return {
        publicationBarrier: null,
        publication: null,
        recoveryFile: pending.document,
        editable: true,
        savedFile: null,
        notice: "原 PUT 已核对；保留此选择显式导入的候选草稿，尚未发布，请核对后保存",
      };
    return {
      publicationBarrier: null,
      publication: null,
      recoveryFile: own ? null : pending.document,
      documentKnown: own,
      editable: own,
      dirty: false,
      savedFile: own ? pending.document : null,
      retainedCandidate: own && sameDocument(state.retainedCandidate, pending.document)
        ? null : state.retainedCandidate,
      draft: { base_rev: timeline.rev, edits: own ? pending.document.edits : [] },
      notice: own
        ? `已保存并重新载入 · rev ${timeline.rev}`
        : "已核对原 PUT 明确回执；当前完整覆盖仍未知，请显式导入核对",
    };
  }
}
