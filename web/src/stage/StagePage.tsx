import "./stage.css";

export const STAGE_WIDTH = 1920;
export const STAGE_HEIGHT = 1080;

export function parseStageMode(search: string): "render" | "preview" {
  return new URLSearchParams(search).get("render") === "1"
    ? "render"
    : "preview";
}

export function StagePage({ search }: { search: string }) {
  const mode = parseStageMode(search);

  // FR-STG-08: render mode has no local clock. T-29 supplies deterministic seek later.
  return (
    <main className="stage-viewport" aria-label="播出舞台" data-mode={mode}>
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
            <span className="stage-edition">THE ARENA</span>
            <div className="stage-empty">
              <span className="stage-orbit" aria-hidden="true">
                ◇
              </span>
              <p className="eyebrow">WAITING FOR THE FIRST HAND</p>
              <h1>好戏，即将开场。</h1>
              <p>等待载入演出时间轴</p>
              <span className="stage-divider" />
            </div>
            <div className="stage-bottom">
              <span>斗地主 · AI 对决</span>
              <span>1920 × 1080</span>
            </div>
          </section>
        </foreignObject>
      </svg>
    </main>
  );
}
