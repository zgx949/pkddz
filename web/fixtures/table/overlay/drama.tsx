/** Offline visual acceptance: public fixture, no service or audio requests. */
import { createRoot } from "react-dom/client";
import { ArenaTable } from "../../../src/table/broadcast/ArenaTable";
import { ArenaPlayback } from "../../../src/arena/view/playback";
import prefixes from "../../../tests/director/fixtures/public-prefixes.json";
import type { Timeline } from "../../../src/shared/types";
import { DramaProvider, DramaToggle, type DramaCue } from "../../../src/table/drama/drama";
import "../../../src/controls/arena/arena.css";
const playback = new ArenaPlayback();
const sample = (prefixes as unknown as Record<string, Timeline>)["6"]!;
playback.accept(sample); playback.seek(1100);
const names = ["傲娇俏皮", "TVB御姐", "安逸川妹"];
const taunts = ["哼，这张大牌可是我的底气", "这手牌你接得住吗", "莫慌嘛，勒个牌才刚刚开场"];
const reasons = ["表面笑嘻嘻，先用小牌探探对面的二", "先保住对子控场，靓牌也要讲出场次序",
  "先把散牌送走，留个大牌兜底才巴适"];
const cues: DramaCue[] = [0, 1, 2].map((seat) => ({ seq: seat, seat: seat as 0 | 1 | 2,
  persona_name: names[seat]!, start_ms: 1000, duration_ms: 1000,
  move_text: "3333", taunt: taunts[seat]!, reason: reasons[seat]!,
  emotion: "smug", is_thinking: false }));
createRoot(document.getElementById("root")!).render(
  <DramaProvider live={{ drama_cues: cues }}><main className="arena-screen">
    <ArenaTable view={playback.getSnapshot()} /><DramaToggle />
  </main></DramaProvider>,
);
