/** Instance-local document backups prove their contents, not current publication. */
import type { OverrideFile } from "../../shared/types";
import { freeze, type DirectorSnapshot } from "./model";

export function retainCandidate(document: OverrideFile): OverrideFile {
  return freeze(structuredClone(document));
}

export function sameDocument(
  left: OverrideFile | null,
  right: OverrideFile,
): boolean {
  const canonical = (file: OverrideFile) => JSON.stringify([
    file.base_rev, file.edits.map((edit) => Object.entries(edit).sort()),
  ]);
  return left !== null && canonical(left) === canonical(right);
}

interface Documents {
  candidate: OverrideFile | null;
  original: OverrideFile | null;
}

/** Selection and reconnect never promote a backup to the current draft. */
export class DirectorDocuments {
  private games = new Map<string, Documents>();
  remember(state: DirectorSnapshot): OverrideFile | null {
    if (!state.game) return null;
    const original = state.recoveryFile ?? state.publicationBarrier?.document ??
      state.savedFile ?? this.games.get(state.game)?.original ?? null;
    this.games.set(state.game, {
      candidate: state.retainedCandidate,
      original,
    });
    return original;
  }
  restore(game: string): Partial<DirectorSnapshot> {
    const documents = this.games.get(game);
    return {
      retainedCandidate: documents?.candidate ?? null,
      recoveryFile: documents?.original ?? null,
    };
  }
}
