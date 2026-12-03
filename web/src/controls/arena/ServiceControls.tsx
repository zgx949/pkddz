import { HappyDock } from "../../table/happy/HappyLayout";
/** Actual game lifecycle controls, deliberately separate from picture playback. */
import type { ArenaController, ArenaSnapshot } from "../../arena/session/controller";
import { STATUS_NAMES, type Control } from "../../arena/session/types";

interface ServiceProps {
  snapshot: ArenaSnapshot;
  controller: ArenaController;
}
function ServiceButtons({ snapshot, controller }: ServiceProps) {
  const { status, live, game, busy, connection } = snapshot;
  const state = live?.status ?? status?.status ?? "idle";
  const owned = game !== null && game === status?.active_game_id;
  const available = connection === "ready" && !busy && owned;
  const active = ["running", "paused", "error"].includes(state);
  const commands: { action: Control; label: string; enabled: boolean }[] = [
    { action: "pause", label: "暂停对局", enabled: state === "running" },
    { action: "resume", label: "继续对局", enabled: state === "paused"
      && !(status?.spending_blocked && status.players.includes("deepseek")) },
    { action: "stop", label: "停止本局", enabled: active },
  ];
  return (
    <div className="arena-service-buttons">
      {commands.map((command) => (
        <button
          key={command.action}
          data-action={command.action}
          disabled={!available || !command.enabled}
          onClick={() => {
            void controller.control(command.action);
          }}
        >
          {command.label}
        </button>
      ))}
    </div>
  );
}
export function ServiceControls({ snapshot, controller }: ServiceProps) {
  const { status, live, game, busy } = snapshot;
  const state = live?.status ?? status?.status ?? "idle";
  return (
    <section className="arena-service" aria-label="对局运行控制">
      <header>
        <h2>本局运行</h2>
        <span>{STATUS_NAMES[state]}</span>
      </header>
      <HappyDock><ServiceButtons snapshot={snapshot} controller={controller} /></HappyDock>
      <p className="arena-help">暂停选手运行；停止后可回放。</p>
      {status?.active_game_id && game !== status.active_game_id && (
        <button onClick={controller.watch} disabled={busy}>
          观看当前进行中的对局
        </button>
      )}
    </section>
  );
}
