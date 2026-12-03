/** Preview consumes T29 StageState; event facts supply read-only history. */
import type { Event } from "../../shared/types";
import type { DirectorSnapshot } from "../session/controller";

export function eventLabel(event: Event): string {
  if (event.type === "ActionPlayed")
    return `座位 ${event.payload.seat} · ${event.payload.move.text}`;
  if (event.type === "TurnStarted")
    return `回合 ${event.payload.turn_id} · 座位 ${event.payload.seat} 思考`;
  if (event.type === "GameFinished" || event.type === "GameForfeited")
    return `${event.type} · ${event.payload.winner_side}`;
  return event.type;
}
function ranks(cards: number[]): string {
  return cards
    .map(
      (card) => "3456789TJQKA2XD"[card < 52 ? Math.floor(card / 4) : card - 39],
    )
    .join("");
}
function thinking(events: readonly Event[], seat: number): number {
  return events.reduce((total, event, index) => {
    if (event.type !== "ActionPlayed" || event.payload.seat !== seat)
      return total;
    const start = [...events.slice(0, index)]
      .reverse()
      .find(
        (item) =>
          item.type === "TurnStarted" &&
          item.payload.turn_id === event.payload.turn_id,
      );
    return (
      total +
      Math.max(
        0,
        event.game_clock_ms - (start?.game_clock_ms ?? event.game_clock_ms),
      )
    );
  }, 0);
}
export function ReplayPreview({ state }: { state: DirectorSnapshot }) {
  if (!state.preview || !state.timeline)
    return (
      <div className="preview-empty">
        <span aria-hidden="true">◇</span>
        <h3>舞台已就绪，等待故事开场</h3>
        <p>选择对局后显示三家手牌与完整演出状态</p>
      </div>
    );
  const preview = state.preview;
  const seq =
    state.timeline.clips.find((clip) => clip.id === preview.overlayClipId)
      ?.event_seq ?? 0;
  const events = state.events.filter((event) => event.seq <= seq);
  const dealt = events.find((event) => event.type === "Dealt");
  return (
    <div className="replay-preview" data-status={preview.overlay.status}>
      <div className="preview-meta">
        <span>{preview.overlay.status}</span>
        <span>
          回合 {preview.overlay.turn_id ?? "—"} · 行动座位{" "}
          {preview.overlay.seat ?? "—"}
        </span>
        <span>
          底牌 {dealt?.type === "Dealt" ? ranks(dealt.payload.bottom) : "—"}
        </span>
      </div>
      <div className="seat-grid">
        {state.timeline.seats.map((seat) => (
          <article
            key={seat.seat}
            className={`seat-card ${preview.overlay.seat === seat.seat ? "active-seat" : ""}`}
          >
            <div className="seat-title">
              <h3>{seat.display_name || seat.agent_id}</h3>
              <span
                className={
                  preview.overlay.landlord_seat === seat.seat
                    ? "landlord"
                    : "farmer"
                }
              >
                {preview.overlay.landlord_seat === seat.seat ? "地主" : "农民"}{" "}
                · {seat.seat}
              </span>
            </div>
            <p className="score">
              {preview.overlay.scores[seat.seat] > 0 ? "+" : ""}
              {preview.overlay.scores[seat.seat]}
              <small>正式积分</small>
            </p>
            <div className="hand" aria-label={`座位 ${seat.seat} 手牌`}>
              {preview.overlay.hands[String(seat.seat) as "0"]
                .split("")
                .map((rank, index) => (
                  <span
                    className={"XD".includes(rank) ? "joker" : ""}
                    key={index}
                  >
                    {rank}
                  </span>
                ))}
              {!preview.overlay.hands[String(seat.seat) as "0"] && (
                <em>空手</em>
              )}
            </div>
            <p className="seat-caption">
              剩余 {preview.overlay.cards_left[String(seat.seat) as "0"]} 张 ·
              动作 {preview.characters[seat.seat].anim}
            </p>
            <p className="muted">
              累计决策 {(thinking(events, seat.seat) / 1000).toFixed(2)}s ·
              token 未提供
            </p>
          </article>
        ))}
      </div>
      <div className="table-center">
        <span>本手牌</span>
        <strong>
          {preview.overlay.last_move
            ? `${preview.overlay.last_move.move.text} · 座位 ${preview.overlay.last_move.seat}`
            : "等待出牌"}
        </strong>
        <p>
          {preview.subtitles
            .map((subtitle) => subtitle.clip.payload.text)
            .join(" / ") || "暂无台词"}
        </p>
      </div>
      <div className="preview-footer">
        <span>镜头 {state.camera ?? preview.camera.preset}</span>
        <span>
          音频{" "}
          {preview.audio.length
            ? preview.audio
                .map(
                  (audio) =>
                    `座位 ${audio.seat} @ ${audio.offsetMs.toFixed(0)}ms`,
                )
                .join(" / ")
            : "静音"}
        </span>
      </div>
    </div>
  );
}
export function EventHistory({
  state,
  selected,
  select,
}: {
  state: DirectorSnapshot;
  selected: number;
  select(seq: number): void;
}) {
  const current =
    state.timeline?.clips.find(
      (clip) => clip.id === state.preview?.overlayClipId,
    )?.event_seq ?? -1;
  return (
    <section className="panel history-panel" aria-labelledby="history-heading">
      <div className="panel-heading">
        <h2 id="history-heading">事件与出牌历史</h2>
        <span>{state.events.length} 条 · 只读</span>
      </div>
      <div className="history-list">
        {!state.events.length && (
          <p className="empty-note">载入对局后可逐事件跳转。</p>
        )}
        {state.events.map((event) => (
          <button
            className={`${event.seq === selected ? "selected" : ""} ${event.seq <= current ? "elapsed" : "future"}`}
            aria-pressed={event.seq === selected}
            key={event.seq}
            onClick={() => select(event.seq)}
          >
            <span>#{event.seq}</span>
            <strong>{eventLabel(event)}</strong>
            <small>{event.game_clock_ms}ms</small>
          </button>
        ))}
      </div>
    </section>
  );
}
