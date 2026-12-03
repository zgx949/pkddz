/** Capture each request boundary; late outcomes settle only their own ledger entry. */
import type { Timeline } from "../../shared/types";
import type { DirectorAdapter } from "./adapter";
import { decodeOverrides, DirectorError } from "../editor/contracts";
import { publicationUncertain } from "./http";
import type { DirectorSnapshot, PublicationBarrier } from "../editor/model";
import { canPublish, PublicationLedger } from "./publication";
import type { ReadStamp } from "../editor/timeline-read";

interface PublicationHost {
  read(): DirectorSnapshot;
  patch(update: Partial<DirectorSnapshot>): void;
  fail(error: unknown): void;
  stamp(): ReadStamp;
  current(stamp: ReadStamp): boolean;
  live(): number;
  fresh(value: Timeline, stamp: ReadStamp): Promise<Timeline | null>;
  accept(value: Timeline): void;
}
interface Attempt {
  barrier: PublicationBarrier;
  stamp: ReadStamp;
  adapter: DirectorAdapter;
  signal: AbortSignal;
}
export class DirectorPublisher {
  readonly ledger = new PublicationLedger();
  constructor(private readonly host: PublicationHost) {}
  private project(attempt: Attempt): void {
    const state = this.host.read();
    if (state.game !== attempt.barrier.game) return;
    const update = this.ledger.project(state.game);
    this.host.patch({
      ...update,
      editable: !update.publicationBarrier && state.documentKnown,
    });
  }
  private async verify(attempt: Attempt, revision: number): Promise<void> {
    const { barrier, stamp, adapter, signal } = attempt;
    stamp.revision = revision;
    stamp.live = this.host.live();
    const candidate = await adapter.timeline(barrier.game, signal);
    const timeline = await this.host.fresh(candidate, stamp);
    if (!timeline) return;
    const update = this.ledger.afterRead(
      this.host.read(), timeline, stamp.selection,
    );
    this.host.accept(timeline);
    this.host.patch({ ...update, saving: false, busy: false });
  }
  private fail(attempt: Attempt, error: unknown): void {
    this.ledger.failed(attempt.barrier, publicationUncertain(error));
    this.project(attempt);
    if (!this.host.current(attempt.stamp)) return;
    this.host.patch({ saving: false });
    this.host.fail(error);
    const pending = this.ledger.get(attempt.barrier.game);
    if (pending && pending.confirmedRev !== null)
      this.host.patch({
        notice: "发布待核查，勿直接重试；旧版本 GET 不能证明原 PUT 已结束",
      });
  }
  async save(adapter: DirectorAdapter, signal: AbortSignal): Promise<void> {
    const state = this.host.read();
    if (!state.draft || !canPublish(state) || this.ledger.get(state.game)) return;
    const stamp = this.host.stamp();
    const attempt: Attempt = {
      barrier: this.ledger.start(
        state.game, stamp.selection, decodeOverrides(state.draft),
      ),
      stamp,
      adapter,
      signal,
    };
    this.host.patch({
      ...this.ledger.project(state.game), saving: true, error: "", notice: "",
    });
    try {
      const revision = await adapter.save(
        state.game, attempt.barrier.document, signal,
      );
      if (!Number.isSafeInteger(revision) ||
        revision !== attempt.barrier.document.base_rev + 1)
        throw new DirectorError("保存响应版本无效", "uncertain");
      this.ledger.acknowledge(attempt.barrier, revision);
      this.project(attempt);
      if (this.host.current(stamp)) {
        this.host.patch({ savedFile: attempt.barrier.document });
        await this.verify(attempt, revision);
      }
    } catch (error) {
      this.fail(attempt, error);
    }
  }
}
