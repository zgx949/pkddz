/** Catalog trust, synchronous faults and concurrent image loads settle together. */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { loadChibiRig } from "../../src/stage/characters/chibi";
import { createPlaceholder, type CharacterRig } from "../../src/stage/characters/placeholder";
import { loadRigs } from "../../src/stage/characters/rigs";
import { sceneTimeline, syntheticVrm } from "./test-support";
import { loadVrm } from "../../src/stage/characters/vrm";

vi.mock("../../src/stage/characters/chibi", () => ({ loadChibiRig: vi.fn() }));
vi.mock("../../src/stage/characters/vrm", () => ({ loadVrm: vi.fn() }));
const seats = sceneTimeline().seats.map((seat) => ({ ...seat, character: "bot" }));
function allocated() {
  const rig = createPlaceholder(0); vi.spyOn(rig, "dispose"); return rig;
}
beforeEach(() => {
  vi.mocked(loadChibiRig).mockReset(); vi.mocked(loadVrm).mockReset();
});

describe("chibi loader settlement", () => {
  it("an own catalog item precedes recognized artwork", async () => {
    const rig = allocated(); vi.mocked(loadVrm).mockResolvedValue(rig);
    const item = { url: "/media/approved.vrm", motions: syntheticVrm().motions };
    const result = await loadRigs([seats[0]!], { bot: item }, "http://localhost");
    expect(loadVrm).toHaveBeenCalledWith(item, "http://localhost");
    expect(loadChibiRig).not.toHaveBeenCalled(); result[0]!.dispose();
  });
  it("inherited catalog entries never authorize VRM loading", async () => {
    const rig = allocated(); vi.mocked(loadChibiRig).mockResolvedValue(rig);
    const catalog = Object.create({ bot: { url: "/media/untrusted.vrm" } });
    await loadRigs([seats[0]!], catalog, "http://localhost");
    expect(loadVrm).not.toHaveBeenCalled();
    expect(loadChibiRig).toHaveBeenCalledWith("bot");
    rig.dispose();
  });
  it("settles a late image after another image rejects and releases it", async () => {
    let finish!: (rig: CharacterRig) => void;
    const late = new Promise<CharacterRig>((resolve) => { finish = resolve; });
    const error = new Error("first PNG failed");
    vi.mocked(loadChibiRig).mockRejectedValueOnce(error).mockReturnValueOnce(late);
    let settled = false;
    const pending = loadRigs(seats.slice(0, 2), {}, "http://localhost")
      .catch((reason: unknown) => { settled = true; return reason; });
    await Promise.resolve(); expect(settled).toBe(false);
    const rig = allocated(); finish(rig); expect(await pending).toBe(error);
    expect(rig.dispose).toHaveBeenCalledOnce();
  });
  it("waits for already-started image work after a synchronous failure", async () => {
    let finish!: (rig: CharacterRig) => void;
    const late = new Promise<CharacterRig>((resolve) => { finish = resolve; });
    const error = new Error("synchronous image constructor");
    vi.mocked(loadChibiRig).mockReturnValueOnce(late).mockImplementationOnce(() => {
      throw error;
    });
    const pending = loadRigs(seats, {}, "http://localhost").catch((reason) => reason);
    const rig = allocated(); finish(rig); expect(await pending).toBe(error);
    expect(loadChibiRig).toHaveBeenCalledTimes(2);
    expect(rig.dispose).toHaveBeenCalledOnce();
  });
  it("prioritizes SecurityError after all image successes are released", async () => {
    const rig = allocated();
    const security = new DOMException("unsafe", "SecurityError");
    vi.mocked(loadChibiRig).mockRejectedValueOnce(new Error("PNG error"))
      .mockResolvedValueOnce(rig).mockRejectedValueOnce(security);
    await expect(loadRigs(seats, {}, "http://localhost")).rejects.toBe(security);
    expect(rig.dispose).toHaveBeenCalledOnce();
  });
  it("unknown names keep the original procedural fallback", async () => {
    const seat = { ...seats[0]!, character: "unknown", agent_id: "unknown",
      display_name: "unknown" };
    const [rig] = await loadRigs([seat], {}, "http://localhost");
    expect(loadChibiRig).not.toHaveBeenCalled(); expect(loadVrm).not.toHaveBeenCalled();
    expect(rig!.scene.getObjectByName("head")).toBeDefined(); rig!.dispose();
  });
});
