/** Exclusive fixture only; no Arena or read-only stage entry point imports this. */
import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import type { Clip } from "../../src/shared/types";
import { evaluate } from "../../src/timeline/evaluate";
import { StageAudioControl, useStageAudio } from "../../src/audio/index";
import type { CueName } from "../../src/audio/types";
import { makeTimeline, voiceClip } from "../../tests/audio/fixtures/input";
import { useTransport, type Transport } from "./transport";
import "./smoke.css";

declare global {
  interface Window {
    audioFixture: {
      set(value: Partial<Transport>): void;
      status(): { time: number; playing: boolean; mode: string };
    };
  }
}

const LABELS: Record<CueName, string> = {
  deal: "发牌刷刷", play: "出牌落桌", pass: "PASS", tick: "闹钟滴答",
  bomb: "炸弹", rocket: "王炸", plane: "飞机", win: "胜利", lose: "落败",
};

function useFixture() {
  const clock = useTransport(); const { transport } = clock;
  const [clips, setClips] = useState<Clip[]>([voiceClip({ duration_ms: 5500 })]);
  const cues = useRef(new Map<string, CueName>()); const sequence = useRef(10);
  const audio = useStageAudio({
    state: evaluate(makeTimeline(clips), transport.time),
    playing: transport.playing, rate: transport.rate, seekId: transport.seekId,
    identity: { gameId: "audio-fixture", revision: transport.revision },
  }, { resolveSoundEffect: (clip) => cues.current.get(clip.id) ?? null });
  useEffect(() => {
    window.audioFixture = {
      set: clock.set, status: () => ({ time: clock.current.current.time,
        playing: clock.current.current.playing, mode: audio.snapshot.mode }),
    };
  }, [audio.snapshot.mode]);
  const cue = (name: CueName) => {
    const id = `local-cue-${++sequence.current}`; cues.current.set(id, name);
    setClips((old) => [...old, {
      id, event_seq: sequence.current, track: "sfx",
      start_ms: Math.ceil(clock.current.current.time + 60),
      duration_ms: 500, payload: {},
    }]);
    clock.set({ playing: true });
  };
  return { ...clock, audio, cue };
}

function Playback({ fixture }: { fixture: ReturnType<typeof useFixture> }) {
  return <section className="transport" aria-label="验收播放控制">
    <button onClick={() => {
      fixture.seek(100); fixture.set({ playing: true });
    }}>播放本地语音</button>
    <button onClick={() => { fixture.set({ playing: false }); }}>暂停</button>
    <button onClick={() => { fixture.seek(600); }}>前往 600ms</button>
    <button onClick={() => { fixture.seek(100); }}>回放</button>
    <button onClick={() => { fixture.set({ rate: 2 }); }}>2×</button>
    <button onClick={() => { fixture.set({ rate: 1 }); }}>1×</button>
  </section>;
}

function Fixture() {
  const fixture = useFixture(); const { transport, audio } = fixture;
  return <main>
    <p className="eyebrow">事项 66 · 专属 fixture · 尚未接入生产 Arena</p>
    <h1>本地声音，轻轻入场</h1>
    <p>先点击开启声音，再播放本地 WAV。语音为本机离线生成的测试台词。</p>
    <section aria-label="声音控制"><StageAudioControl audio={audio} /></section>
    <Playback fixture={fixture} />
    <output aria-live="off">{Math.round(transport.time)} ms · {transport.rate}×
      · {audio.snapshot.mode}</output>
    <section aria-label="轻音效试播" className="cues">
      {(Object.keys(LABELS) as CueName[]).map((name) =>
        <button key={name} onClick={() => { fixture.cue(name); }}>
          {LABELS[name]}
        </button>)}
    </section>
    <p className="notice">默认静音。离开页面即释放资源；失败会显示固定提示。
      本页仅作本地验收，不访问任何对局或付费服务。</p>
  </main>;
}

createRoot(document.getElementById("root")!).render(<Fixture />);
