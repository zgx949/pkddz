/** Display regressions cover ordering, inventory, explicit motion and empty states. */
import { render } from "@testing-library/react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { evaluate } from "../../../src/timeline/evaluate";
import { StageOverlay } from "../../../src/table/overlay/StageOverlay";
import { cardFaces, rankCounts, rankForId, RANKS } from "../../../src/table/cards/card-model";
import { TurnClock } from "../../../src/table/overlay/TurnClock";
import { sample } from "./test-support";

describe("paper cards and spectator inventory", () => {
  it("maps all 54 core IDs and sorts ranks then ♠♥♣♦ without mutating input", () => {
    const ids = Array.from({ length: 54 }, (_, id) => id).reverse();
    const original = [...ids];
    const text = ids.map(rankForId).join("");
    const faces = cardFaces(text, ids);
    expect(faces.slice(0, 6).map(({ rank, suit }) => rank + suit)).toEqual([
      "D",
      "X",
      "2♠",
      "2♥",
      "2♣",
      "2♦",
    ]);
    expect(faces.slice(-4).map(({ suit }) => suit)).toEqual(["♠", "♥", "♣", "♦"]);
    expect(faces).toHaveLength(54);
    expect(ids).toEqual(original);
  });
  it("sorts ranks alone and declines incorrect or duplicate suit evidence", () => {
    expect(
      cardFaces("3TAXD2KQJ987654")
        .map(({ rank }) => rank)
        .join(""),
    ).toBe("DX2AKQJT9876543");
    expect(cardFaces("33", [0, 0]).every(({ suit }) => suit === "")).toBe(true);
    expect(cardFaces("3", [4])[0]?.suit).toBe("");
  });
  it.each(["base", "bomb", "finished", "zero_dealt", "visible_resume"])(
    "%s keeps 54 ranks across played and remaining cards",
    (name) => {
      const fixture = sample(name);
      fixture.timeline.clips
        .filter((clip) => clip.track === "overlay")
        .forEach((clip) => {
          if (clip.payload.status === "CREATED") return;
          const played = fixture.events
            .filter(
              (event) => event.type === "ActionPlayed" && event.seq <= clip.event_seq,
            )
            .flatMap((event) => {
              if (event.type === "ActionPlayed") return event.payload.card_ids;
              return [];
            });
          const counts = rankCounts(clip.payload.hands);
          expect(counts.map(({ rank }) => rank)).toEqual(RANKS);
          expect(
            counts.reduce((total, item) => total + item.count, played.length),
          ).toBe(54);
          counts.forEach(({ rank, count }) => {
            const total = count + played.filter((id) => rankForId(id) === rank).length;
            let maximum = 4;
            if (rank === "X" || rank === "D") maximum = 1;
            expect(total).toBe(maximum);
          });
        });
    },
  );
  it("waits with three card backs and fifteen dashes before a real deal", () => {
    const timeline = sample("zero_created").timeline;
    const { container } = render(
      <StageOverlay
        state={evaluate(timeline, 0)}
        seats={timeline.seats}
        durationMs={0}
        playing={false}
        hud={{ bottomCards: [0, 1, 2] }}
      />,
    );
    expect(container.querySelectorAll(".hud-backs span")).toHaveLength(3);
    expect(container.querySelectorAll('.hud-recorder [data-count="—"]')).toHaveLength(
      15,
    );
    expect(container.querySelectorAll(".hud-card")).toHaveLength(0);
  });
  it("shows exactly 20/17/17 cards, long names, authentic bottom, and no controls",
    () => {
    const timeline = structuredClone(sample("zero_dealt").timeline);
    timeline.seats[0]!.display_name =
      "DeepSeek 超长中文模型名称 / model-version-20261129";
    const { container } = render(
      <StageOverlay
        state={evaluate(timeline, 0)}
        seats={timeline.seats}
        durationMs={0}
        playing={false}
        hud={{ bottomCards: [17, 18, 19] }}
      />,
    );
    expect(container.querySelectorAll(".hud-seat-0 .hud-card")).toHaveLength(20);
    expect(container.querySelectorAll(".hud-seat-1 .hud-card")).toHaveLength(17);
    expect(container.querySelectorAll(".hud-seat-2 .hud-card")).toHaveLength(17);
    expect(container.querySelectorAll(".hud-bottom [data-card-id]")).toHaveLength(3);
    expect(
      container.querySelector("button,a,input,select,textarea,[tabindex]"),
    ).toBeNull();
  });
});
describe("controlled show flourishes and clock", () => {
  it("uses ceil seconds, clamps the ring and marks urgent/frozen controlled values",
    () => {
    const { container, rerender } = render(
      <TurnClock
        timer={{ seat: 0, remainingMs: 10001, maxMs: 120000, frozen: false }}
      />,
    );
    expect(container.textContent).toBe("11");
    expect(container.querySelector('[data-urgent="true"]')).toBeNull();
    rerender(
      <TurnClock timer={{ seat: 0, remainingMs: 9999, maxMs: 120000, frozen: true }} />,
    );
    expect(container.textContent).toBe("10");
    expect(
      container.querySelector('[data-urgent="true"][data-frozen="true"]'),
    ).toBeTruthy();
    rerender(<TurnClock />);
    expect(container.textContent).toBe("--");
  });
  it.each(["base", "bomb", "finished", "visible_resume"])(
    "%s is byte-identical after forward/reverse seek and remount",
    (name) => {
      const timeline = sample(name).timeline;
      const times = [0, 12, 800, 1100, 5200, timeline.duration_ms];
      const html = (time: number) =>
        renderToStaticMarkup(
          <StageOverlay
            state={evaluate(timeline, time)}
            seats={timeline.seats}
            durationMs={timeline.duration_ms}
            playing={false}
          />,
        );
      const forward = times.map(html);
      expect([...times].reverse().map(html).reverse()).toEqual(forward);
    },
  );
  it("draws bomb only in its actual interval and deals only from existing progress",
    () => {
    const timeline = sample("bomb").timeline;
    const html = (time: number) =>
      renderToStaticMarkup(
        <StageOverlay
          state={evaluate(timeline, time)}
          seats={timeline.seats}
          durationMs={timeline.duration_ms}
          playing={false}
        />,
      );
    expect(html(799)).not.toContain("炸弹特效");
    expect(html(1000)).toContain("炸弹特效");
    expect(html(1000)).not.toEqual(html(1200));
    expect(html(3000)).not.toContain("炸弹特效");
    const dealt = sample("visible_resume").timeline;
    const state = evaluate(dealt, 12);
    const markup = renderToStaticMarkup(
      <StageOverlay
        state={state}
        seats={dealt.seats}
        durationMs={dealt.duration_ms}
        playing={false}
      />,
    );
    expect(markup).toContain('data-deal-progress="0.45454545454545453"');
    expect(markup).not.toContain("translate(0px, 0px) rotate(0deg)");
    expect(state.overlay.cards_left).toEqual({ "0": 20, "1": 17, "2": 17 });
  });
});
