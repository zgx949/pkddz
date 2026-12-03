/** DEV-only visual specimen: no fetch, service writes, model or TTS requests. */
import { createRoot } from "react-dom/client";
import { HappyLayout } from "../../../src/table/happy/HappyLayout";
import { HappyTable } from "../../../src/table/happy/HappyTable";
import { ArenaPage } from "../../../src/pages/ArenaPage";
import { ShowmatchPage } from "../../../src/pages/ShowmatchPage";
import { ShowmatchControls } from "../../../src/controls/showmatch/ShowmatchControls";
import { ShowmatchInfo } from "../../../src/controls/showmatch/ShowmatchInfo";
import { ShowmatchTransport } from "../../../src/controls/showmatch/ShowmatchTransport";
import { useShowmatch } from "../../../src/showmatch/session/use-showmatch";
import { useShowmatchAudio } from "../../../src/showmatch/view/use-showmatch-audio";
import { showmatchHud } from "../../../src/showmatch/view/hud";
import type { ShowmatchApi } from "../../../src/api/showmatch/api";
import type { ShowmatchPlaybackState } from "../../../src/showmatch/view/playback";
import type { ArenaStatus } from "../../../src/arena/session/types";
import { showmatch_live, showmatch_timeline, showmatch_status } from "../../../src/shared/contract-samples";
import { evaluateShowmatch } from "../../../src/timeline/showmatch-evaluate";
import { DramaProvider } from "../../../src/table/drama/drama";
import { evaluate } from "../../../src/timeline/evaluate";
import prefixes from "../../../tests/director/fixtures/public-prefixes.json";
import type { Timeline, ShowmatchDramaCue, SeatPresentation } from "../../../src/shared/types";
import { rankForId } from "../../../src/table/cards/card-model";
import { happyTimeline, liftAt, LIFT_SUFFIX } from "../../../src/table/happy/timing";
import "../../../src/styles.css";
import { ProviderCatalog } from "../../../src/controls/settings/ProviderSettings";
import { offlineInspection } from "../../../tests/arena/inspection-test-support";
const inspection = offlineInspection();

if (!import.meta.env.DEV) throw new Error("Visual preview is development-only");
const config: ArenaStatus = { enabled: true, deepseek_configured: true,
  model_id: "deepseek-flash", configured_players: ["deepseek", "openai", "claude", "gemini", "greedy_bot", "random_bot"],
  active_game_id: null, status: "idle", players: ["greedy_bot", "greedy_bot", "random_bot"],
  calls: 0, cost_usd: null, reserved_usd: "0", game_cap_usd: "2", total_cap_usd: "20",
  spent_usd: "0", spending_blocked: false, budget_limit_enabled: true, error: null };
const noWrite = async (): Promise<never> => { throw new Error("只读视觉样本，未连接对局服务"); };
const api: ShowmatchApi = { config: async () => config,
  status: async () => ({ enabled: true, active: null }), live: async () => structuredClone(showmatch_live),
  create: noWrite, control: noWrite, budget: noWrite, reconcile: noWrite };
const scene = new URLSearchParams(location.search).get("scene") ?? "idle";
const names = ["DeepSeek", "Claude", "Gemini"];
const seats = names.map((name, seat) => ({ seat, agent_id: name.toLowerCase(), display_name: name,
  character: name.toLowerCase(), voice: "" })) as SeatPresentation[];
function Preview() {
  const { snapshot, controller } = useShowmatch(api);
  const bid = evaluateShowmatch(showmatch_timeline, 2200);
  if (bid.kind !== "bid") throw new Error("Expected bidding fixture");
  const locked = evaluateShowmatch(showmatch_timeline, 5200);
  if (locked.kind !== "play") throw new Error("Expected playing fixture");
  const source = (prefixes as unknown as Record<string, Timeline>)[scene === "hand20" ? "3" : "5"]!;
  const prepared = happyTimeline(source)!;
  const beat = prepared.clips.find((clip) => clip.id.endsWith(LIFT_SUFFIX));
  const time = scene === "bidding" ? 2200 : scene === "lift" && beat
    ? beat.start_ms + 225 : source.duration_ms;
  const evaluated = evaluate(scene === "lift" ? prepared : source, time);
  const play = scene === "hand3" ? { ...evaluated, overlay: { ...evaluated.overlay,
    hands: { ...evaluated.overlay.hands, "0": "DX7", "2": evaluated.overlay.hands["2"].replace("X", "") } } } : evaluated;
  // Synthetic, explicit suit fixture; the real rank-only bid protocol is unchanged.
  const deck = Array.from({ length: 54 }, (_, id) => id);
  const idsFor = (text: string) => [...text].map((rank) => {
    const at = deck.findIndex((id) => rankForId(id) === rank);
    if (at < 0) throw new Error("Invalid specimen hand");
    return deck.splice(at, 1)[0]!;
  });
  const cardIdsBySeat = { "0": idsFor(play.overlay.hands["0"]),
    "1": idsFor(play.overlay.hands["1"]), "2": idsFor(play.overlay.hands["2"]) };
  const lastMoveCardIds = idsFor(play.overlay.last_move?.move.text ?? "");
  const lift = scene === "lift" ? liftAt(prepared, time) : null;
  const pending = lift ? [...lift.text] : [];
  const selectedIds = lift ? cardIdsBySeat[String(lift.seat) as "0" | "1" | "2"].filter((id) => {
    const at = pending.indexOf(rankForId(id));
    if (at < 0) return false;
    pending.splice(at, 1); return true;
  }) : null;
  const state = scene === "bidding" ? { ...bid, seats } : {
    ...locked, kind: "play" as const,
    timeMs: time, localTimeMs: time, seats, state: play,
    timeline: showmatch_timeline,
  };
  const view: ShowmatchPlaybackState = { timeline: showmatch_timeline, state,
    time, mode: "replay", playing: false, rate: 1, camera: null, seekCommandId: 0, presentationRate: 1 };
  const audio = useShowmatchAudio(view, false);
  const cues = names.map((name, seat) => ({ seq: seat, seat, start_ms: 0, duration_ms: 60000,
    persona_name: name, move_text: "", taunt: ["这把地主，归我啦！", "细佬，识唔识打牌呀？", "莫慌，好戏才刚开始。 "][seat],
    reason: ["先留住大牌，等你们先出招。", "看住大王，后面才有机会。", "这手顺子能把节奏抢回来。"][seat],
    emotion: "smug" })) as ShowmatchDramaCue[];
  if (scene === "long") for (const cue of cues) {
    cue.taunt = cue.taunt.repeat(8); cue.reason = cue.reason.repeat(8);
  }
  const noop = () => {};
  const demoSnapshot = { ...snapshot, game: "visual-sample", service: { enabled: true as const, active: { ...showmatch_status, game_id: "visual-sample" } } };
  return <DramaProvider live={{ drama_cues: cues }}>
    <HappyLayout mode="happy" game="visual-sample" connected active audio={audio}
      inspection={inspection}
      fault={scene === "fault" ? "左方席 · claude-haiku-5-5 · 第 12 步：API 请求超时，对局异常暂停。请检查接口连接。" : ""}
      stop={scene === "fault" ? noop : undefined}
      limited lineup="DeepSeek / Claude / Gemini" multiplier={4}
      settings={<><ShowmatchControls snapshot={demoSnapshot} controller={controller} />
        <ShowmatchInfo snapshot={demoSnapshot} controller={controller} />
        <ShowmatchTransport view={view} audio={audio} hideAudio playback={{ toggle: noop, follow: noop, seek: noop, speed: noop, camera: noop } as never} /></>}>
      <HappyTable mode="happy" bid={state.kind === "bid" ? state : null}
        selection={lift ? { ...lift, ids: selectedIds } : null}
        state={state.kind === "play" ? state.state : null} seats={seats}
        hud={state.kind === "play" ? { ...showmatchHud(state), cardIdsBySeat, lastMoveCardIds } : null}
        duration={60000} time={time} playing={false} idleNames={names} />
    </HappyLayout>
  </DramaProvider>;
}
const classicApi = { status: async () => config, live: noWrite, budget: noWrite, create: noWrite, control: noWrite, reconcile: noWrite };
createRoot(document.getElementById("root")!).render(<ProviderCatalog api={inspection}>{scene === "classic" ? <ArenaPage api={classicApi} /> : scene === "idle" ? <ShowmatchPage api={api} /> : <Preview />}</ProviderCatalog>);
