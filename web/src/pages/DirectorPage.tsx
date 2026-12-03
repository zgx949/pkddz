/** FR-DIR-01–04: operational referee workspace, never an event editor. */
import { useEffect, useState, useSyncExternalStore } from "react";
import type { CameraPreset } from "../shared/types";
import { createNetworkAdapter, type DirectorAdapter } from "../director/session/adapter";
import type { ClockSource } from "../director/preview/clock";
import { DirectorController } from "../director/session/controller";
import { errorSummary } from "../director/editor/contracts";
import { EditPanel } from "../director/editor/EditPanel";
import { AgentLogPanel } from "../audit/agent-logs/AgentLogPanel";
import { useLinkedGame } from "../director/session/use-linked-game";
import { ReplayPreview, EventHistory } from "../director/preview/ReplayPreview";
import { WindowStageSink, type StageTimelineSink } from "../director/preview/stage-sink";
import "../director/session/director.css";
import "../director/session/responsive.css";

const cameras: { value: CameraPreset; label: string }[] = [
  { value: "wide", label: "全景" },
  { value: "top", label: "牌桌俯视" },
  { value: "closeup_0", label: "座位 0 特写" },
  { value: "closeup_1", label: "座位 1 特写" },
  { value: "closeup_2", label: "座位 2 特写" },
];
const statusNames = {
  disconnected: "尚未连接服务",
  connecting: "正在连接服务",
  connected: "同步已连接",
  failed: "同步连接失败",
};
function formatTime(ms: number): string {
  const seconds = Math.floor(ms / 1000);
  return `${Math.floor(seconds / 60)
    .toString()
    .padStart(
      2,
      "0",
    )}:${(seconds % 60).toString().padStart(2, "0")}.${Math.floor(ms % 1000)
    .toString()
    .padStart(3, "0")}`;
}
export interface DirectorPageProps {
  adapter?: DirectorAdapter;
  clock?: ClockSource;
  stageSink?: StageTimelineSink;
}

export function DirectorPage({
  adapter,
  clock,
  stageSink,
}: DirectorPageProps = {}) {
  const [windows] = useState(() => new WindowStageSink());
  const [controller] = useState(
    () => new DirectorController(clock, stageSink ?? windows),
  );
  const state = useSyncExternalStore(controller.subscribe, controller.snapshot);
  const linkedGame = useLinkedGame(state, controller);
  const [logAdapter, setLogAdapter] = useState(adapter);
  const [origin, setOrigin] = useState(window.location.origin);
  const [token, setToken] = useState("");
  const [localError, setLocalError] = useState("");
  const [selectedGame, setSelectedGame] = useState("");
  const [selectedEvent, setSelectedEvent] = useState(0);
  useEffect(() => {
    windows.onReady = controller.synchronize;
    if (adapter) void controller.connect(adapter);
    return () => {
      windows.onReady = undefined;
      controller.dispose();
    };
  }, [adapter, controller, windows]);
  useEffect(() => {
    setSelectedGame("");
  }, [state.track]);
  useEffect(() => {
    setSelectedEvent(0);
  }, [state.game]);
  const connect = () => {
    try {
      const network = createNetworkAdapter({ origin, token });
      setLogAdapter(network);
      setToken("");
      setLocalError("");
      void controller.connect(network);
    } catch (error) {
      setLocalError(errorSummary(error));
    }
  };
  const openStage = (event: React.MouseEvent<HTMLAnchorElement>) => {
    event.preventDefault();
    if (!windows.open()) setLocalError("舞台窗口未打开，请允许本机弹出窗口");
  };
  const loaded = state.timeline !== null;
  return (
    <div className="director-shell">
      <header className="topbar">
        <a className="brand" href="/director" aria-label="PKDDZ 导演工作台">
          <b className="brand-mark">PK</b>
          <span>
            PKDDZ<small>AI 斗地主擂台</small>
          </span>
        </a>
        <nav aria-label="主导航">
          <a href="/director" aria-current="page">
            导演工作台
          </a>
          <a href="/stage" target="_blank" onClick={openStage}>
            打开舞台 ↗
          </a>
        </nav>
        <span className={`connection ${state.connection}`} role="status">
          <i aria-hidden="true">●</i>
          <span>{statusNames[state.connection]}</span>
        </span>
      </header>
      <main className="workspace">
        <div className="workspace-heading">
          <div>
            <p className="eyebrow">DIRECTOR / LIVE REPLAY</p>
            <h1>让每一手，都有好镜头。</h1>
          </div>
          <span className="quiet-tag">2D 导演台 · 事件只读</span>
        </div>
        {(state.error || localError) && (
          <div role="alert" className="error-banner">
            {localError || state.error}
          </div>
        )}
        {state.notice && (
          <p role="status" className="notice-banner">
            {state.notice}
          </p>
        )}
        <section
          className="panel connection-panel"
          aria-labelledby="source-heading"
        >
          <div className="panel-heading">
            <h2 id="source-heading">对局来源</h2>
            <span>{state.busy ? "正在载入…" : "裁判权限"}</span>
          </div>
          <div className="connection-form">
            <label>
              服务地址
              <input
                type="url"
                value={origin}
                onChange={(event) => setOrigin(event.target.value)}
                autoComplete="off"
                spellCheck={false}
              />
            </label>
            <label>
              裁判凭证
              <input
                type="password"
                value={token}
                onChange={(event) => setToken(event.target.value)}
                autoComplete="off"
                placeholder="仅保存在本页内存"
              />
            </label>
            <button onClick={connect} disabled={!token}>
              连接服务
            </button>
            <button
              onClick={controller.disconnect}
              disabled={state.connection === "disconnected"}
            >
              断开
            </button>
          </div>
          <div className="source-selects">
            <label>
              赛道
              <select
                value={state.track}
                onChange={(event) =>
                  void controller.selectTrack(event.target.value)
                }
                disabled={!state.tracks.length}
              >
                {!state.tracks.length && <option value="">等待赛道</option>}
                {state.tracks.map((track) => (
                  <option key={track.id} value={track.id}>
                    {track.name} · {track.finished}/{track.total}
                  </option>
                ))}
              </select>
            </label>
            <label>
              对局
              <select
                value={selectedGame}
                onChange={(event) => setSelectedGame(event.target.value)}
                disabled={!state.games.length}
              >
                <option value="">选择对局</option>
                {state.games.map((game) => (
                  <option key={game.id} value={game.id}>
                    {game.id} · {game.status}
                  </option>
                ))}
              </select>
            </label>
            <button
              className="primary"
              disabled={!selectedGame || state.busy}
              onClick={() => void controller.load(selectedGame)}
            >
              载入对局
            </button>
            <button
              disabled={!loaded || state.busy || state.saving}
              onClick={() => void controller.reload()}
            >
              重新载入时间轴
            </button>
          </div>
        </section>
        <div className="director-grid">
          <section
            className="panel preview-panel"
            aria-labelledby="preview-heading"
          >
            <div className="panel-heading">
              <h2 id="preview-heading">舞台预览</h2>
              <span>
                {loaded
                  ? `${state.game} / rev ${state.timeline?.rev}`
                  : "尚未载入对局"}
              </span>
            </div>
            <ReplayPreview state={state} />
          </section>
          <section
            className="panel playback-panel"
            aria-labelledby="playback-heading"
          >
            <div className="panel-heading">
              <h2 id="playback-heading">演出控制</h2>
              <span>{state.playing ? "播放中" : "已暂停"}</span>
            </div>
            <div className="playback-content">
              <p className="time-display" aria-label="演出时间">
                {formatTime(state.time)}
                <small> / {formatTime(state.timeline?.duration_ms ?? 0)}</small>
              </p>
              <label className="seek-label">
                演出位置
                <input
                  aria-label="演出位置"
                  type="range"
                  min="0"
                  max={state.timeline?.duration_ms ?? 0}
                  step="1"
                  value={Math.floor(state.time)}
                  disabled={!loaded}
                  onChange={(event) =>
                    controller.seek(Number(event.target.value))
                  }
                />
              </label>
              <div className="transport">
                <button disabled={!loaded} onClick={() => controller.seek(0)}>
                  回到开场
                </button>
                <button
                  className="primary"
                  disabled={!loaded}
                  onClick={controller.play}
                >
                  {state.playing ? "暂停" : "播放"}
                </button>
                <button
                  disabled={!loaded}
                  onClick={() =>
                    controller.seek(state.timeline?.duration_ms ?? 0)
                  }
                >
                  跳到终局
                </button>
              </div>
              <label>
                跳转毫秒
                <input
                  aria-label="跳转毫秒"
                  type="number"
                  min="0"
                  max={state.timeline?.duration_ms ?? 0}
                  value={Math.floor(state.time)}
                  disabled={!loaded}
                  onChange={(event) => {
                    if (event.target.value !== "")
                      controller.seek(Number(event.target.value));
                  }}
                />
              </label>
              <label>
                播放速度
                <select
                  value={state.rate}
                  disabled={!loaded}
                  onChange={(event) =>
                    controller.speed(Number(event.target.value))
                  }
                >
                  {[0.5, 1, 1.5, 2, 4, 8].map((rate) => (
                    <option key={rate} value={rate}>
                      {rate}×
                    </option>
                  ))}
                </select>
              </label>
              <label>
                手动镜头
                <select
                  disabled={!loaded}
                  value={state.camera ?? "auto"}
                  onChange={(event) =>
                    controller.camera(
                      event.target.value === "auto"
                        ? null
                        : (event.target.value as CameraPreset),
                    )
                  }
                >
                  <option value="auto">跟随时间轴 / 清除覆盖</option>
                  {cameras.map((camera) => (
                    <option key={camera.value} value={camera.value}>
                      {camera.label}
                    </option>
                  ))}
                </select>
              </label>
              <p className="muted">
                当前镜头：{state.camera ?? state.preview?.camera.preset ?? "—"}{" "}
                · {state.camera ? "手动覆盖" : "跟随时间轴"}
              </p>
              <div className="marker-list" aria-label="精彩标记">
                {state.timeline?.markers.map((marker, index) => (
                  <button
                    key={index}
                    onClick={() => controller.seek(marker.t_ms)}
                  >
                    ★ {marker.label} · {formatTime(marker.t_ms)}
                  </button>
                ))}
              </div>
            </div>
          </section>
        </div>
        <div className="director-grid lower-grid">
          <EventHistory
            state={state}
            selected={selectedEvent}
            select={(seq) => {
              setSelectedEvent(seq);
              controller.jump(seq);
            }}
          />
          <EditPanel
            controller={controller}
            state={state}
            selectedEvent={selectedEvent}
            selectEvent={setSelectedEvent}
          />
        </div>
        <AgentLogPanel game={selectedGame || state.game || linkedGame}
          reader={state.connection === "disconnected" ? undefined : logAdapter?.agentLogs} />
        <footer className="workspace-footer">
          <span>PKDDZ / 导演工作台</span>
          <span>事件是事实，时间轴负责演出。</span>
        </footer>
      </main>
    </div>
  );
}
