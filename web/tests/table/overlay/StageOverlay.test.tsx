/** Real T25/T29/fold samples prove presentation, rather than invented game state. */
import { act, render, screen } from "@testing-library/react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { evaluate } from "../../../src/timeline/evaluate";
import { immutableCopy } from "../../../src/timeline/state";
import { StagePage } from "../../../src/pages/StagePage";
import { StageOverlay, readHand, formatTime } from "../../../src/table/overlay/StageOverlay";
import { TestClock, TestSocket, playhead, sample, samples, settled, timelineCopy } from "./test-support";

describe("pure stage presentation of real folded facts", () => {
  it.each(Object.keys(samples))("%s: all overlays show exactly the fold hands, counts and formal scores", (name) => {
    const fixture = sample(name); const timeline = immutableCopy(fixture.timeline);
    const before = JSON.stringify(timeline);
    for (const clip of timeline.clips.filter((item) => item.track === "overlay")) {
      const state = evaluate(timeline, clip.start_ms);
      const html = renderToStaticMarkup(<StageOverlay state={state} seats={timeline.seats}
        durationMs={timeline.duration_ms} playing={false} />);
      expect(state.overlay).toEqual(fixture.folds[String(clip.event_seq)]);
      for (const seat of timeline.seats) {
        const key = String(seat.seat) as "0" | "1" | "2";
        if (state.overlay.hands[key]) expect(html).toContain(`手牌：${readHand(state.overlay.hands[key])}`);
        expect(html).toContain(seat.display_name);
      }
      expect(html.match(/正式分/g)).toHaveLength(3);
      expect(html.match(/stage-role is-landlord/g)).toHaveLength(1);
      expect(html).not.toMatch(/<(button|input|select|textarea|a)[ >]/);
    }
    expect(JSON.stringify(timeline)).toBe(before);
  });
  it("reads ten and jokers in Chinese, keeping empty hand separate from PASS", () => {
    expect(readHand("3TAXD")).toBe("三、十、A、小王、大王");
    const timeline = sample("finished").timeline;
    render(<StageOverlay state={evaluate(timeline, timeline.duration_ms)} seats={timeline.seats}
      durationMs={timeline.duration_ms} playing={false} />);
    expect(screen.getByText("空手")).toBeDefined(); expect(screen.getByText("正式终局")).toBeDefined();
    expect(screen.getByText("+2")).toBeDefined(); expect(screen.getAllByText("-1")).toHaveLength(2);
    expect(screen.getByText("本局结束")).toBeDefined(); expect(screen.getByText("无活动行动座位")).toBeDefined();
  });
  it("keeps one PASS's pending move, clears on two, and shows PASS only in its cue interval", () => {
    const timeline = sample("base").timeline;
    const passClips = timeline.clips.filter((clip) => clip.track === "subtitle"
      && /不起|不出|PASS/.test(clip.payload.text));
    expect(passClips.length).toBeGreaterThan(0);
    const pass = passClips[0]!;
    if (pass.track !== "subtitle") throw new Error("Missing PASS subtitle");
    const state = evaluate(timeline, pass.start_ms);
    expect(state.overlay.last_move).not.toBeNull();
    const cleared = timeline.clips.filter((clip) => clip.track === "overlay")
      .find((clip) => clip.start_ms > pass.start_ms && clip.payload.last_move === null);
    expect(cleared).toBeDefined();
    const { rerender } = render(<StageOverlay state={state} seats={timeline.seats}
      durationMs={timeline.duration_ms} playing={false} />);
    expect(screen.getByText(pass.payload.text)).toBeDefined();
    rerender(<StageOverlay state={evaluate(timeline, cleared!.start_ms)} seats={timeline.seats}
      durationMs={timeline.duration_ms} playing={false} />);
    expect(screen.getByText("无待压制牌")).toBeDefined();
  });
  it("uses left-closed subtitle/audio boundaries and source offsets through arbitrary seek", () => {
    const timeline = sample("set_taunt").timeline;
    const { rerender, container } = render(<StageOverlay state={evaluate(timeline, 999.5)}
      seats={timeline.seats} durationMs={timeline.duration_ms} playing={false} />);
    expect(container.querySelector(".stage-subtitles")?.textContent).toBe("");
    const state = evaluate(timeline, 1000);
    rerender(<StageOverlay state={state} seats={timeline.seats} durationMs={timeline.duration_ms} playing={false} />);
    expect(screen.getByText("新台词")).toBeDefined(); expect(state.audio[0]?.offsetMs).toBe(0);
    expect(evaluate(timeline, 4300.5).audio[0]?.offsetMs).toBe(3300.5);
    rerender(<StageOverlay state={evaluate(timeline, 4301)} seats={timeline.seats}
      durationMs={timeline.duration_ms} playing={false} />);
    expect(screen.queryByText("新台词")).toBeNull();
    expect(formatTime(61002.9)).toBe("01:01.002");
  });
  it("distinguishes created empty hands, suspended turn and resumed actions", () => {
    const created = sample("zero_created").timeline;
    const { rerender } = render(<StageOverlay state={evaluate(created, 0)} seats={created.seats}
      durationMs={0} playing={false} />);
    expect(screen.getAllByText("尚未发牌")).toHaveLength(3);
    expect(screen.queryByText("空手")).toBeNull();
    const suspended = sample("suspended").timeline;
    rerender(<StageOverlay state={evaluate(suspended, suspended.duration_ms)} seats={suspended.seats}
      durationMs={suspended.duration_ms} playing={false} />);
    expect(screen.getByText("对局已挂起")).toBeDefined();
    expect(screen.getByText("行动已挂起")).toBeDefined();
    const resumed = sample("visible_resume").timeline;
    const thinking = resumed.clips.find((clip) => clip.track.startsWith("anim:")
      && "anim" in clip.payload && clip.payload.anim === "think");
    expect(thinking).toBeDefined();
    rerender(<StageOverlay state={evaluate(resumed, thinking!.start_ms)} seats={resumed.seats}
      durationMs={resumed.duration_ms} playing={true} />);
    expect(screen.getAllByText("思考").length).toBeGreaterThan(0);
  });
});

describe("stage page assembly", () => {
  it.each(["", "?render=1"])("%s remains control-free loaded and unloaded", async (search) => {
    const timeline = timelineCopy(); const socket = new TestSocket(); const clock = new TestClock();
    const { container, unmount } = render(<StagePage search={search} socket={() => socket}
      clock={clock} loader={async () => timeline} />);
    expect(screen.getByText("等待载入演出时间轴")).toBeDefined();
    await act(async () => { socket.message(playhead({ game_id: timeline.game_id, t_ms: 1500 })); await settled(); });
    expect(screen.getByLabelText("演出时间")).toBeDefined();
    expect(container.querySelectorAll("button,a,input,select,textarea,[role=button],nav")).toHaveLength(0);
    expect(container.querySelectorAll(".stage-seat")).toHaveLength(3);
    expect(container.querySelector("svg")?.getAttribute("viewBox")).toBe("0 0 1920 1080");
    if (search) {
      act(() => { window.__seek?.(4301); });
      expect(container.querySelector("time")?.textContent).toContain("00:04.301");
    } else expect(window.__seek).toBeUndefined();
    unmount(); expect(window.__seek).toBeUndefined(); expect(socket.close).toHaveBeenCalledTimes(1);
    expect([...socket.listeners.values()].every((set) => set.size === 0)).toBe(true);
  });
  it("restores a preexisting trusted render callback on unmount", () => {
    const previous = vi.fn(); window.__seek = previous;
    const { unmount } = render(<StagePage search="?render=1" socket={() => null} />);
    expect(window.__seek).not.toBe(previous); unmount(); expect(window.__seek).toBe(previous);
    delete window.__seek;
  });
});
