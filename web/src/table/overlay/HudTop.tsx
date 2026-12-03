/** Public bottom cards and the all-table spectator rank inventory. */
import type { StageState } from "../../timeline/state";
import { Cards, CardBacks } from "../cards/Cards";
import { faceLabel, rankCounts, rankForId, validCardIds } from "../cards/card-model";
import type { HudFacts } from "./hud-facts";
export function HudTop({ state, hud }: { state: StageState; hud?: HudFacts | null }) {
  const ids = hud?.bottomCards;
  let bottom = <CardBacks />;
  if (state.overlay.status !== "CREATED" && ids?.length === 3 && validCardIds(ids)) {
    bottom = <Cards text={ids.map(rankForId).join("")} ids={ids} />;
  }
  const text = hud?.bottomText;
  if (state.overlay.status !== "CREATED" && typeof text === "string"
    && /^[3456789TJQKA2XD]{3}$/.test(text)) bottom = <Cards text={text} />;
  return <>
    <p className="hud-mode">{hud?.modeLabel ?? "正式赛 · 固定分 ±2/±1"}</p>
    <section className="hud-bottom" aria-label="底牌">
      <span>底牌</span>{bottom}<small>地主持有</small>
    </section>
    <section className="hud-recorder" aria-label="全桌余牌 · 观众视角">
      <header>全桌余牌 <span>观众视角</span></header>
      <div>{rankCounts(state.overlay.hands).map(({ rank, count }) => {
        let value = String(count);
        if (state.overlay.status === "CREATED") value = "—";
        return <span key={rank} data-count={value} data-rank={rank}>
          <b>{faceLabel(rank)}</b><strong>{value}</strong>
        </span>;
      })}</div>
    </section>
  </>;
}
