/** Music controls remain independent of master sound and native gesture IO. */
import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { StageAudioControl } from "../../../src/audio/StageAudioControl";
import { DEFAULT_MUSIC } from "../../../src/audio/bgm/types";

it("adjusts only music preference and volume with accessible native controls", () => {
  const setEnabled = vi.fn(); const setVolume = vi.fn();
  const mute = vi.fn(); const enable = vi.fn(async () => {});
  render(<StageAudioControl audio={{ snapshot: { mode: "muted", issue: null },
    mute, enable, music: { snapshot: DEFAULT_MUSIC, setEnabled, setVolume } }} />);
  const toggle = screen.getByRole("checkbox", { name: "背景音乐" });
  const slider = screen.getByRole("slider", { name: "音乐音量" });
  expect((toggle as HTMLInputElement).checked).toBe(true);
  expect((slider as HTMLInputElement).value).toBe("12");
  fireEvent.click(toggle); expect(setEnabled).toHaveBeenCalledWith(false);
  fireEvent.change(slider, { target: { value: "30" } });
  expect(setVolume).toHaveBeenCalledWith(.3);
  expect(mute).not.toHaveBeenCalled(); expect(enable).not.toHaveBeenCalled();
});
