/** End a write's local wait even when an injected transport ignores cancellation. */
import { ArenaError } from "../../arena/session/decode";
import type { PollClock } from "../../arena/session/controller";
import type { ArenaStatus } from "../../arena/session/types";

const WRITE_TIMEOUT_MS = 10000;
export function writeDeadline(
  operation: (signal: AbortSignal) => Promise<ArenaStatus>,
  pending: AbortController,
  clock: PollClock,
): Promise<ArenaStatus> {
  let timeout: ReturnType<typeof setTimeout>;
  let release = () => {};
  const waiting = new Promise<ArenaStatus>((resolve, reject) => {
    const abort = () => reject(new DOMException("Aborted", "AbortError"));
    pending.signal.addEventListener("abort", abort, { once: true });
    release = () => pending.signal.removeEventListener("abort", abort);
    timeout = clock.later(() => {
      reject(new ArenaError("操作等待超时，结果不确定，正在核对服务"));
      pending.abort();
    }, WRITE_TIMEOUT_MS);
    Promise.resolve()
      .then(() => {
        if (pending.signal.aborted) throw new DOMException("Aborted", "AbortError");
        return operation(pending.signal);
      })
      .then(resolve, reject);
  });
  return waiting.finally(() => {
    release();
    clock.clear(timeout);
  });
}
