import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { SeatIndex, ShowmatchDramaCue } from "../../../src/shared/types";
import { evaluate } from "../../../src/timeline/evaluate";
import { evaluateShowmatch } from "../../../src/timeline/showmatch-evaluate";
import { fullTimeline } from "../../timeline/showmatch-test-support";
import { timeline } from "../../arena/test-support";
import { DramaProvider } from "../../../src/table/drama/drama";
import { SEATS, visualSeat } from "../../../src/table/frame/spectator";
import { HappyLayout } from "../../../src/table/happy/HappyLayout";
import { HappyTable } from "../../../src/table/happy/HappyTable";
import type { AudioControl } from "../../../src/audio/useStageAudio";
import { happyTimeline, liftAt, LIFT_SUFFIX } from "../../../src/table/happy/timing";

afterEach(cleanup);
const audio = { snapshot: { mode: "muted", issue: null }, enable: async () => {}, mute: () => {} } as AudioControl;
function specimen(bidding = false, lifting = false, skipSelection?: () => void) {
  const source = timeline("5");
  const prepared = happyTimeline(source)!;
  const beat = prepared.clips.find((clip) => clip.id.endsWith(LIFT_SUFFIX))!;
  const time = lifting ? beat.start_ms + 225 : 850;
  const state = evaluate(lifting ? prepared : source, time);
  const seats = source.seats.map((seat, index) => ({ ...seat, display_name: `选手${index}` }));
  const bid = evaluateShowmatch(fullTimeline(), 2200);
  if (bid.kind !== "bid") throw new Error("Missing bidding");
  const cues: ShowmatchDramaCue[] = SEATS.map((seat) => ({ seat, seq: seat,
    start_ms: 0, duration_ms: 60000, persona_name: `选手${seat}`, move_text: "",
    taunt: `公开嘴炮${seat}`, reason: `私密策略${seat}`, emotion: "smug" }));
  return <DramaProvider live={{ drama_cues: cues }}>
    <HappyLayout mode={bidding ? "happy" : "classic"} game="specimen" connected
      audio={audio} limited lineup="选手0 / 选手1 / 选手2" scores={[7, 8, 9]} settings={null}>
      <HappyTable mode={bidding ? "happy" : "classic"} idleNames={[]}
        bid={bidding ? { ...bid, seats } : null} state={bidding ? null : state} seats={seats}
        time={time} duration={source.duration_ms} playing={Boolean(skipSelection)} skipSelection={skipSelection}
        selection={lifting ? liftAt(prepared, time) : null} />
    </HappyLayout></DramaProvider>;
}
function choose(seat: SeatIndex) {
  fireEvent.click(within(screen.getByRole("group", { name: "观战视角" }))
    .getByRole("button", { name: new RegExp(`^${String.fromCharCode(65 + seat)}`) }));
}
describe("three physical seats rotate together", () => {
  it.each(SEATS)("preserves the original ring for perspective %s", (perspective) => {
    const { container } = render(specimen()); choose(perspective);
    expect(SEATS.map((seat) => visualSeat(seat, perspective))).toEqual(
      perspective === 0 ? [0, 1, 2] : perspective === 1 ? [2, 0, 1] : [1, 2, 0]);
    for (const seat of SEATS) {
      const position = visualSeat(seat, perspective);
      const panel = container.querySelector(`.hud-seat[data-seat="${seat}"]`)!;
      expect(panel.classList.contains(`hud-seat-${position}`)).toBe(true);
      expect(panel.querySelector("h2")?.textContent).toBe(`选手${seat}`);
      expect(container.querySelector(`.happy-portrait[data-seat="${seat}"]`)?.classList.contains(`happy-portrait-${position}`)).toBe(true);
      expect(container.querySelector(`.drama-seat[data-seat="${seat}"]`)?.classList.contains(`drama-seat-${position}`)).toBe(true);
      expect(container.querySelector(`.happy-move-lane[data-seat="${seat}"]`)?.classList.contains(`happy-move-lane-${position}`)).toBe(true);
    }
    const last = container.querySelector<HTMLElement>(".hud-last-move")!;
    expect(Number(last.dataset.position)).toBe(visualSeat(Number(last.dataset.seat) as SeatIndex, perspective));
    expect(container.querySelector(".happy-crown")?.parentElement?.getAttribute("data-seat")).toBe("0");
    expect(container.querySelector(".happy-totals b")?.textContent).toBe(String(7 + perspective));
  });
  it("switches through both portraits and nameplates without losing the selected playhead", () => {
    const { container } = render(specimen());
    const before = container.querySelector(".hud-move-pattern")?.textContent;
    fireEvent.click(container.querySelector<HTMLButtonElement>('.happy-portrait[data-seat="2"]')!);
    expect(container.querySelector(".happy-table")?.getAttribute("data-perspective")).toBe("2");
    fireEvent.click(container.querySelector<HTMLButtonElement>('.hud-seat[data-seat="1"] button')!);
    expect(container.querySelector(".happy-table")?.getAttribute("data-perspective")).toBe("1");
    expect(container.querySelector(".hud-move-pattern")?.textContent).toBe(before);
  });
  it.each(SEATS)("rotates bidding hands and gold action stamps at perspective %s", (perspective) => {
    const { container } = render(specimen(true)); choose(perspective);
    for (const seat of SEATS) expect(container.querySelector(`.hud-seat[data-seat="${seat}"]`)
      ?.classList.contains(`hud-seat-${visualSeat(seat, perspective)}`)).toBe(true);
    for (const stamp of container.querySelectorAll<HTMLElement>(".bid-bubble"))
      expect(stamp.classList.contains(`bid-bubble-${visualSeat(Number(stamp.dataset.seat) as SeatIndex, perspective)}`)).toBe(true);
  });
});
describe("live spectator privacy", () => {
  it.each(SEATS)("keeps only perspective %s cards and OS, retaining every public taunt", (perspective) => {
    const { container } = render(specimen()); choose(perspective);
    fireEvent.click(screen.getByRole("button", { name: "上帝视角：开" }));
    for (const seat of SEATS) {
      const panel = container.querySelector(`.hud-seat[data-seat="${seat}"]`)!;
      if (seat === perspective) {
        expect(panel.querySelectorAll(".hud-card").length).toBeGreaterThan(0);
        expect(screen.getByLabelText("内心独白").textContent).toContain(`私密策略${seat}`);
      } else {
        expect(panel.querySelectorAll(".hud-card, [data-rank], [data-card-id]")).toHaveLength(0);
        expect(panel.querySelectorAll(".happy-card-back").length).toBeGreaterThan(0);
        expect(container.textContent).not.toContain(`私密策略${seat}`);
      }
      expect(container.textContent).toContain(`公开嘴炮${seat}`);
    }
    expect(container.querySelectorAll(".hud-last-move .hud-card").length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("button", { name: "隐藏对手牌" }));
    expect(container.querySelectorAll(".happy-card-back")).toHaveLength(0);
    expect(screen.getAllByLabelText("内心独白")).toHaveLength(3);
  });
  it("applies privacy immediately when rotating and respects the independent OS toggle", () => {
    const { container } = render(specimen());
    fireEvent.click(screen.getByRole("button", { name: "上帝视角：开" })); choose(2);
    expect(screen.getByLabelText("内心独白").textContent).toContain("私密策略2");
    expect(container.textContent).not.toContain("私密策略0");
    fireEvent.click(screen.getByRole("button", { name: "内心弹幕：开" }));
    expect(screen.queryByLabelText("内心独白")).toBeNull();
    expect(screen.queryByLabelText("内心弹幕")).toBeNull();
    expect(screen.getAllByLabelText("嘴炮气泡")).toHaveLength(3);
  });
  it("skips hidden opponents' lift while keeping the protagonist's full selection beat", () => {
    const { container } = render(specimen(false, true));
    expect(container.querySelectorAll('[data-selected="true"]').length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("button", { name: "上帝视角：开" }));
    expect(container.querySelectorAll('[data-selected="true"]').length).toBeGreaterThan(0);
    choose(1);
    expect(container.querySelectorAll('[data-selected="true"]')).toHaveLength(0);
    expect(container.querySelectorAll('.hud-seat[data-seat="0"] .happy-card-back').length).toBeGreaterThan(0);
    choose(0);
    expect(container.querySelectorAll('[data-selected="true"]').length).toBeGreaterThan(0);
  });
  it("also hides bidding opponents without revealing ranks", () => {
    const { container } = render(specimen(true));
    fireEvent.click(screen.getByRole("button", { name: "上帝视角：开" }));
    expect(container.querySelectorAll('.hud-seat-0 .hud-card').length).toBeGreaterThan(0);
    expect(container.querySelectorAll('.hud-seat-1 .hud-card, .hud-seat-2 .hud-card')).toHaveLength(0);
    expect(container.querySelectorAll('.happy-hidden-hand')).toHaveLength(2);
  });
  it("requests direct landing for a hidden opponent and leaves protagonist lift intact", () => {
    const skip = vi.fn(); render(specimen(false, true, skip));
    fireEvent.click(screen.getByRole("button", { name: "上帝视角：开" }));
    expect(skip).not.toHaveBeenCalled(); choose(1);
    expect(skip).toHaveBeenCalledOnce();
  });
});
