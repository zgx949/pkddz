/** Real-time service metadata is labelled separately from the selected picture. */
import type { ShowmatchLive } from "../../shared/types";
import type { ShowmatchSnapshot } from "./controller";
export const SHOW_STATUS = {
  running: "对局进行中", paused: "对局已暂停", finished: "本局已结束",
  stopped: "本场已停止", error: "服务异常", history_readonly: "历史只读",
};
export function ShowmatchThinking({ live }: { live: ShowmatchLive | null }) {
  const seat = live?.thinking_physical_seat;
  if (seat === null || seat === undefined || live?.status !== "running") return null;
  return <p>{live.roster[seat].display_name} · 等待选手行动</p>;
}
export function ShowmatchInfo({ snapshot }: { snapshot: ShowmatchSnapshot }) {
  const live = snapshot.live;
  const config = snapshot.config;
  let status = "尚未开局";
  if (snapshot.service?.active) status = SHOW_STATUS[snapshot.service.active.status];
  return <section className="showmatch-info" aria-label="实时服务信息">
    <h2>实时服务 · {status}</h2>
    <p role="status">{snapshot.error}</p>
    <ShowmatchThinking live={live} />
    {live && <p>模型调用 {live.calls} 次 · 本局费用 ${live.cost_usd ?? "待核对"}
      <br />共享预留 ${live.reserved_usd} · 已支出 ${live.spent_usd ?? "待核对"}</p>}
    {config && <p>服务模型 {config.model_id}<br />每局上限 ${config.game_cap_usd}
      · 总上限 ${config.total_cap_usd}</p>}
  </section>;
}
