import { render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ShowmatchStageView } from "../../src/pages/ShowmatchStageView";
import { api, live } from "./test-support";
import { showmatchAudioAllowed } from "../../src/showmatch/view/audio-policy";
import { ShowmatchPlayback } from "../../src/showmatch/view/playback";
import { fullTimeline } from "../timeline/showmatch-test-support";

const observed = vi.hoisted(() => ({ allowed: [] as boolean[] }));
vi.mock("../../src/table/broadcast/ShowmatchTable", () => ({ ShowmatchTable: () => null }));
vi.mock("../../src/showmatch/view/use-showmatch-audio", () => ({
  useShowmatchAudio: (_view: unknown, allowed: boolean) => {
    observed.allowed.push(allowed);
    return { snapshot: { mode: "muted", issue: null },
      enable: async () => {}, mute: () => {} };
  },
}));

it.each(["stopped", "error"] as const)("isolates %s standalone screen audio", async (status) => {
  const service = api();
  vi.mocked(service.live).mockResolvedValue(live({ status, error: null }));
  const view = render(<ShowmatchStageView api={service} search={`?game=${live().game_id}`} />);
  await waitFor(() => expect(screen.getByText(status === "stopped"
    ? "本场已停止" : "服务异常")).toBeTruthy());
  expect(observed.allowed.at(-1)).toBe(false); view.unmount();
});

it("allows only connected running, unfinished finished and active replay", () => {
  const playback = new ShowmatchPlayback(() => 0);
  const timeline = fullTimeline(); playback.accept(timeline, true);
  const active = playback.getSnapshot();
  expect(showmatchAudioAllowed(true, "running", active)).toBe(true);
  expect(showmatchAudioAllowed(true, "finished", active)).toBe(true);
  expect(showmatchAudioAllowed(true, "paused", active)).toBe(false);
  expect(showmatchAudioAllowed(false, "running", active)).toBe(false);
  playback.seek(50); playback.toggle();
  const replay = playback.getSnapshot();
  expect(showmatchAudioAllowed(true, "paused", replay)).toBe(true);
  expect(showmatchAudioAllowed(true, "stopped", replay)).toBe(false);
  expect(showmatchAudioAllowed(true, "error", replay)).toBe(false);
  expect(showmatchAudioAllowed(false, "finished", replay)).toBe(false);
});
