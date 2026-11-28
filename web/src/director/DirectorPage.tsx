import { useShellStore } from "../shared/shell-store";
import "./director.css";

export function DirectorPage() {
  const source = useShellStore((state) => state.source);
  return (
    <div className="director-shell">
      <header className="topbar">
        <a className="brand" href="/director" aria-label="PKDDZ 导演工作台">
          <span className="brand-mark">
            P<span>K</span>
          </span>
          <span>
            PKDDZ<small>AI 斗地主擂台</small>
          </span>
        </a>
        <nav aria-label="主导航">
          <a href="/director" aria-current="page">
            导演工作台
          </a>
          <a href="/stage" target="_blank" rel="noreferrer">
            打开舞台 <span aria-hidden="true">↗</span>
          </a>
        </nav>
        <span className="connection">
          <i />
          尚未连接服务
        </span>
      </header>

      <main className="workspace">
        <section className="workspace-heading">
          <div>
            <p className="eyebrow">DIRECTOR WORKSPACE</p>
            <h1>让每一手，都有好镜头。</h1>
          </div>
          <span className="quiet-tag">演出准备中</span>
        </section>

        <div className="workspace-grid">
          <aside
            className="panel source-panel"
            aria-labelledby="source-heading"
          >
            <div className="panel-heading">
              <h2 id="source-heading">对局来源</h2>
              <span>01</span>
            </div>
            <div className="source-empty">
              <span className="outline-card" aria-hidden="true">
                ♧
              </span>
              <h3>{source?.label ?? "尚未载入对局"}</h3>
              <p>接入赛事数据后，在这里选择一场对局开始回放。</p>
              <span className="quiet-tag">等待数据接入</span>
            </div>
            <div className="source-note">
              <span className="status-dot" />
              事件是事实，时间轴负责演出。
            </div>
          </aside>

          <section
            className="panel preview-panel"
            aria-labelledby="preview-heading"
          >
            <div className="panel-heading">
              <h2 id="preview-heading">舞台预览</h2>
              <span>1920 × 1080</span>
            </div>
            <div className="preview-placeholder">
              <span className="frame-corner corner-tl" />
              <span className="frame-corner corner-br" />
              <div className="preview-center">
                <span className="stage-symbol" aria-hidden="true">
                  ◇
                </span>
                <h3>舞台已就绪，等待故事开场</h3>
                <p>载入时间轴后显示演出画面</p>
              </div>
              <span className="frame-caption">STAGE / 16:9</span>
            </div>
            <div className="preview-footer">
              <span>
                <i className="status-dot" />
                等待时间轴
              </span>
              <p>舞台在独立页面输出，适合 OBS 采集</p>
            </div>
          </section>

          <aside
            className="panel detail-panel"
            aria-labelledby="detail-heading"
          >
            <div className="panel-heading">
              <h2 id="detail-heading">演出信息</h2>
              <span>02</span>
            </div>
            <dl>
              <div>
                <dt>当前对局</dt>
                <dd>未选择</dd>
              </div>
              <div>
                <dt>时间轴</dt>
                <dd>未载入</dd>
              </div>
              <div>
                <dt>同步连接</dt>
                <dd>未建立</dd>
              </div>
            </dl>
            <div className="detail-note">
              <span aria-hidden="true">↗</span>
              <h3>导演与舞台，各就各位</h3>
              <p>在工作台安排演出，让舞台保持纯净的播出画面。</p>
            </div>
          </aside>
        </div>

        <section
          className="panel timeline-panel"
          aria-labelledby="timeline-heading"
        >
          <div className="panel-heading">
            <h2 id="timeline-heading">时间轴</h2>
            <span>尚无片段</span>
          </div>
          <div className="timeline-empty">
            <span className="timeline-lines" aria-hidden="true" />
            <p>载入对局后，镜头、动作与声音将在这里展开。</p>
          </div>
        </section>
        <footer className="workspace-footer">
          <span>PKDDZ / 导演工作台</span>
          <span>先记录事实，再编排演出。</span>
        </footer>
      </main>
    </div>
  );
}
