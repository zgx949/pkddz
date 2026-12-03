/** Rank-only bottom cards and inventory from the selected bidding snapshot. */
import type { BidStageState } from "../../timeline/showmatch-state";
import { CardBacks, Cards } from "../cards/Cards";
import { faceLabel, rankCounts } from "../cards/card-model";
export function BidMultiplier({ multiplier }: { multiplier: number }) {
  return <div className="bid-multiplier" aria-label={`叫抢倍数 ×${multiplier}`}>
    <span>叫抢倍数</span><strong>×{multiplier}</strong>
  </div>;
}
export function BidTop({ state }: { state: BidStageState }) {
  const view = state.overlay;
  let bottom = <CardBacks />;
  if (view.bottom_cards !== null) bottom = <Cards text={view.bottom_cards} />;
  const hands = { "0": view.hands[0], "1": view.hands[1], "2": view.hands[2] };
  return <>
    <p className="hud-mode">欢乐叫抢 · 正式分 ±2/±1</p>
    <BidMultiplier multiplier={view.bid_multiplier} />
    <section className="hud-bottom" aria-label="底牌">
      <span>底牌</span>{bottom}<small>锁定后揭示</small>
    </section>
    <section className="hud-recorder" aria-label="全桌余牌 · 观众视角">
      <header>全桌余牌 <span>观众视角</span></header>
      <div>{rankCounts(hands).map(({ rank, count }) => <span key={rank}
        data-count={count} data-rank={rank}>
        <b>{faceLabel(rank)}</b><strong>{count}</strong>
      </span>)}</div>
    </section>
  </>;
}
