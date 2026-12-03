import { useEffect, useState } from "react";
import { flushSync } from "react-dom";
import { createTimelineBridge } from "../table/overlay/bridge";
import type { StageClock } from "../table/frame/clock";
import type { TimelineLoader } from "../table/overlay/contracts";
import { StageOverlay } from "../table/overlay/StageOverlay";
import { installRenderSeek } from "../table/frame/render-seek";
import { localStageSocket, StageSync, type SocketFactory, type StageSnapshot } from "../table/frame/sync";
import { SceneBackground } from "../stage/render/SceneBackground";
import "../stage/stage.css";

declare global { interface Window { __seek?: (time: number) => void } }

export const STAGE_WIDTH = 1920;
export const STAGE_HEIGHT = 1080;

export function parseStageMode(search: string): "render" | "preview" {
  return new URLSearchParams(search).get("render") === "1"
    ? "render"
    : "preview";
}

export interface StagePageProps {
  search: string;
  loader?: TimelineLoader;
  socket?: SocketFactory;
  clock?: StageClock;
}

export function StagePage({ search, loader, socket, clock }: StagePageProps) {
  const mode = parseStageMode(search);
  const [snapshot, setSnapshot] = useState<StageSnapshot | null>(null);
  useEffect(() => {
    const bridge = createTimelineBridge(window);
    let latest: typeof bridge.latest | undefined;
    if (loader === undefined) latest = bridge.latest;
    const sync = new StageSync({ render: mode === "render", loader: loader ?? bridge.load,
      socket: socket ?? (() => localStageSocket(window.location)), clock,
      onOpen: bridge.ready, latest });
    const unsubscribe = sync.subscribe(() => setSnapshot(sync.getSnapshot()));
    let unsubscribeBridge = () => {};
    if (loader === undefined) {
      unsubscribeBridge = bridge.subscribe((_identity, timeline) => sync.refresh(timeline));
    }
    const seek = (time: number) => { flushSync(() => sync.seek(time)); };
    let releaseSeek = () => {};
    if (mode === "render") releaseSeek = installRenderSeek(window, seek);
    setSnapshot(sync.getSnapshot());
    sync.start();
    return () => {
      unsubscribeBridge(); unsubscribe(); sync.dispose(); bridge.dispose();
      releaseSeek();
    };
  }, [mode, loader, socket, clock]);
  const state = snapshot?.state;
  const timeline = snapshot?.timeline;
  return (
    <main className="stage-viewport" aria-label="播出舞台" data-mode={mode}
      data-sync={snapshot?.status ?? "waiting"}
      data-camera={snapshot?.cameraOverride ?? state?.camera.preset ?? "wide"}>
      <SceneBackground state={state} seats={timeline?.seats}
        cameraOverride={snapshot?.cameraOverride ?? null} />
      <svg
        className="stage-surface"
        viewBox={`0 0 ${STAGE_WIDTH} ${STAGE_HEIGHT}`}
        preserveAspectRatio="xMidYMid meet"
        role="presentation"
      >
        <foreignObject width={STAGE_WIDTH} height={STAGE_HEIGHT}>
          <section className="stage-canvas" aria-label="1920 × 1080 舞台画布">
            <div className="stage-wordmark">
              PKDDZ<span>AI 斗地主擂台</span>
            </div>
            {state && timeline ? <StageOverlay state={state} seats={timeline.seats}
              durationMs={timeline.duration_ms} playing={snapshot?.playing ?? false} /> : <>
              <span className="stage-edition">THE ARENA</span>
              <div className="stage-empty">
              <span className="stage-orbit" aria-hidden="true">
                ◇
              </span>
              <p className="eyebrow">WAITING FOR THE FIRST HAND</p>
              <h1>好戏，即将开场。</h1>
              <p>等待载入演出时间轴</p>
              <p className="stage-wait-detail">{snapshot?.status === "load-error"
                ? "时间轴校验或载入失败，等待可信来源重新载入"
                : "由同源导演窗口或可信时间轴加载器提供"}</p>
              <span className="stage-divider" />
              </div>
            </>}
            <div className="stage-bottom">
              <span>斗地主 · AI 对决</span>
              <span>{snapshot?.status === "disconnected" ? "同步已断开 · 画面保持" : "1920 × 1080 · 2D 舞台"}</span>
            </div>
          </section>
        </foreignObject>
      </svg>
    </main>
  );
}
