import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ArenaTable } from "../../../src/table/broadcast/ArenaTable";
import { ArenaPlayback } from "../../../src/arena/view/playback";
import { timeline } from "../../arena/test-support";
import { ShowmatchTable } from "../../../src/table/broadcast/ShowmatchTable";
import { ShowmatchPlayback } from "../../../src/showmatch/view/playback";
import { showmatch_timeline } from "../../../src/shared/contract-samples";
import { DramaOverlay, DramaProvider, DramaToggle, validDramaCues,
  type DramaCue } from "../../../src/table/drama/drama";

vi.mock("../../../src/stage/render/SceneBackground", () => ({ SceneBackground: () => null }));
afterEach(cleanup);
const cue: DramaCue = { seq: 4, seat: 2, persona_name: "安逸川妹", start_ms: 100,
  duration_ms: 500, move_text: "3333", taunt: "莫慌嘛", reason: "先把散牌送走",
  emotion: "smug", is_thinking: false };
function sample(time: number, cues = [cue], thinkingSeat: 0 | 1 | 2 | null = null) {
  return <DramaProvider live={{ drama_cues: cues }}><DramaToggle />
    <DramaOverlay time={time} thinkingSeat={thinkingSeat} /></DramaProvider>;
}
it("matches left-closed/right-open speech intervals and supports replay seeking", () => {
  const view = render(sample(99));
  expect(screen.queryByLabelText("嘴炮气泡")).toBeNull();
  view.rerender(sample(100));
  expect(screen.getByLabelText("嘴炮气泡").textContent).toContain("莫慌嘛");
  expect(screen.getByLabelText("内心独白").textContent).toContain(cue.reason);
  view.rerender(sample(599));
  expect(screen.getByLabelText("嘴炮气泡")).toBeTruthy();
  view.rerender(sample(600));
  expect(screen.queryByLabelText("嘴炮气泡")).toBeNull();
  expect(screen.queryByLabelText("内心独白")).toBeNull();
  expect(screen.getByLabelText("内心弹幕")).toBeTruthy();
  view.rerender(sample(100));
  expect(screen.getByLabelText("嘴炮气泡")).toBeTruthy();
});
it("toggles audience thoughts and thinking while retaining spoken taunts", () => {
  render(sample(100, [cue], 1));
  expect(screen.getByLabelText("人设思考中").textContent).toContain("阿姐");
  fireEvent.click(screen.getByRole("button", { name: "内心弹幕：开" }));
  expect(screen.queryByLabelText("内心独白")).toBeNull();
  expect(screen.queryByLabelText("内心弹幕")).toBeNull();
  expect(screen.queryByLabelText("人设思考中")).toBeNull();
  expect(screen.getByLabelText("嘴炮气泡")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "内心弹幕：关" }));
  expect(screen.getByLabelText("内心独白")).toBeTruthy();
});
it("does not render empty shells, shows at most two thoughts and expires the lane", () => {
  const view = render(sample(100, [{ ...cue, taunt: "", reason: "" }]));
  expect(screen.queryByLabelText("牌桌小剧场")).toBeNull();
  const cues = [cue, { ...cue, seq: 5 }, { ...cue, seq: 6 }];
  view.rerender(sample(100, cues));
  expect(screen.getByLabelText("内心弹幕").children).toHaveLength(2);
  view.rerender(sample(6100, cues));
  expect(screen.queryByLabelText("牌桌小剧场")).toBeNull();
});
it("positions both modes by physical seat using their selected playhead", () => {
  const classic = new ArenaPlayback();
  classic.accept(timeline("6")); classic.seek(100);
  const modern = new ShowmatchPlayback();
  modern.accept(structuredClone(showmatch_timeline));
  const play = showmatch_timeline.segments.find((segment) => segment.kind === "play")!;
  modern.seek(play.start_ms);
  const cues = [cue, { ...cue, seq: 5, start_ms: play.start_ms }];
  const view = render(<DramaProvider live={{ drama_cues: cues }}>
    <ArenaTable view={classic.getSnapshot()} /></DramaProvider>);
  expect(screen.getByLabelText("嘴炮气泡").parentElement?.dataset.seat).toBe("2");
  view.rerender(<DramaProvider live={{ drama_cues: cues }}>
    <ShowmatchTable view={modern.getSnapshot()} /></DramaProvider>);
  expect(screen.getByLabelText("嘴炮气泡").parentElement?.dataset.seat).toBe("2");
});
it("rejects malformed optional sidecars and accepts absent legacy sidecars", () => {
  expect(validDramaCues(undefined)).toBe(true);
  expect(validDramaCues([cue])).toBe(true);
  expect(validDramaCues([{ ...cue, seat: true }])).toBe(false);
  expect(validDramaCues([{ ...cue, duration_ms: -1 }])).toBe(false);
  expect(validDramaCues([{ ...cue, reason: {} }])).toBe(false);
});
it("keeps overlapping cues in one physical-seat bubble and restores earlier speech on seek", () => {
  const later = { ...cue, seq: 5, start_ms: 200, taunt: "后来的一句" };
  const view = render(sample(250, [later, cue]));
  expect(screen.getAllByLabelText("嘴炮气泡")).toHaveLength(1);
  expect(screen.getByLabelText("嘴炮气泡").textContent).toContain(later.taunt);
  view.rerender(sample(150, [later, cue]));
  expect(screen.getByLabelText("嘴炮气泡").textContent).toContain(cue.taunt);
});
