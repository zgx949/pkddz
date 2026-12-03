/** Merge HTTP prefixes with immutable WS suffixes without losing diagnostics. */
import type { Event } from "../../shared/types";
import { decodeEvents, DirectorError } from "../editor/contracts";
import { freeze } from "../editor/model";

function canonical(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
  if (value && typeof value === "object")
    return `{${Object.keys(value)
      .sort()
      .map(
        (key) =>
          `${JSON.stringify(key)}:${canonical((value as Record<string, unknown>)[key])}`,
      )
      .join(",")}}`;
  return JSON.stringify(value);
}

export class DirectorFacts {
  private records = new Map<number, Event>();
  private prefix: readonly Event[] = [];
  loading = true;
  liveVersion = 0;
  diagnostic = "";
  constructor(private readonly game: string) {}
  snapshot(): readonly Event[] {
    return this.prefix;
  }
  presentationSeq(): number {
    return (
      [...this.prefix]
        .reverse()
        .find(
          (event) =>
            event.type !== "ToolCalled" && event.type !== "ActionRejected",
        )?.seq ?? -1
    );
  }
  private diagnose(message: string): never {
    this.diagnostic = message;
    throw new DirectorError(message);
  }
  private check(event: Event): void {
    const existing = this.records.get(event.seq);
    if (existing && canonical(existing) !== canonical(event))
      this.diagnose("同一事件序号内容矛盾，请重新载入对局核查");
  }
  private drain(): void {
    const next = [...this.prefix];
    while (this.records.has(next.length))
      next.push(this.records.get(next.length)!);
    this.prefix = freeze(next);
    if (!this.loading && this.records.size > next.length)
      this.diagnose("事件流不连续，请重新载入对局");
  }
  live(value: Event): boolean {
    const event = decodeEvents([value], this.game, value.seq)[0]!;
    this.check(event);
    if (this.records.has(event.seq)) return false;
    this.records.set(event.seq, freeze(event));
    this.liveVersion++;
    this.drain();
    return true;
  }
  merge(value: Event[]): void {
    const events = decodeEvents(value, this.game);
    events.forEach((event) => this.check(event));
    events.forEach((event) => this.records.set(event.seq, freeze(event)));
    this.loading = false;
    this.drain();
  }
}
