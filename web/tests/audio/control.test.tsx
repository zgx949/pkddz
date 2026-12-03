/** Accessible control and hook clean up isolated ownership under StrictMode. */
import { StrictMode } from "react";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { StageAudioControl } from "../../src/audio/StageAudioControl";
import { click, harness, makeFrame, settle } from "./test-support";
import { useStageAudio, type AudioControl } from "../../src/audio/useStageAudio";

describe("independent Chinese audio control", () => {
  it("labels state and announces a redacted persistent failure", () => {
    const mute = vi.fn(); const enable = vi.fn(async () => {});
    const audio: AudioControl = {
      snapshot: { mode: "enabled", issue: "本地声音暂不可用，可静音后重试。" },
      mute, enable,
    };
    render(<StageAudioControl audio={audio} />);
    const button = screen.getByRole("button", { name: "静音" });
    expect(button.getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByRole("status").textContent).toContain("本地声音暂不可用");
    fireEvent.click(button); expect(mute).toHaveBeenCalledTimes(1);
  });

  it("shows unavailable environment without creating any runtime", () => {
    function Fixture() {
      return <StageAudioControl audio={useStageAudio(makeFrame(200))} />;
    }
    render(<Fixture />);
    const button = screen.getByRole("button", { name: "开启声音" });
    expect(button.hasAttribute("disabled")).toBe(true);
    expect(screen.getByRole("status").textContent).toContain("当前环境保持静音");
  });

  it("StrictMode owns a fresh silent instance and closes it", async () => {
    const h = harness(); let control: AudioControl | null = null;
    function Fixture() {
      control = useStageAudio(makeFrame(200), {
        available: () => true, audioFactory: h.audioFactory,
        clock: () => 0, origin: "http://localhost:5173",
      });
      return <StageAudioControl audio={control} />;
    }
    const view = render(<StrictMode><Fixture /></StrictMode>);
    expect(h.audioFactory).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "开启声音" }));
    await settle(); expect(h.audioFactory).not.toHaveBeenCalled();
    await act(async () => { await control!.enable(click); await settle(); });
    expect(screen.getByRole("button", { name: "静音" })).toBeDefined();
    act(() => { window.dispatchEvent(new Event("pagehide")); });
    expect(h.runtime.close).toHaveBeenCalledTimes(1);
    act(() => { window.dispatchEvent(new Event("pageshow")); });
    expect(screen.getByRole("button", { name: "开启声音" })).toBeDefined();
    expect(h.audioFactory).toHaveBeenCalledTimes(1);
    view.unmount(); expect(h.runtime.close).toHaveBeenCalledTimes(1);
    expect(h.handles[0]!.stop).toHaveBeenCalledTimes(1); h.audio.dispose();
  });
});
