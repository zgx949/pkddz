// @vitest-environment node
import { execFileSync } from "node:child_process";
import { mkdtemp, readFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import Ajv2020 from "ajv/dist/2020.js";
import { describe, expect, expectTypeOf, it } from "vitest";
import schema from "../../src/shared/contracts.schema.json";
import {
  backendEvents,
  overlayExamples,
  overlayPayloads,
  refereeView,
} from "../../src/shared/contract-samples";
import type {
  Clip,
  Event,
  JsonValue,
  NonPassMove,
  OverlayPayload,
  OverrideFile,
  RefereeView,
  WireMove,
  WsMessage,
} from "../../src/shared/types";

const webRoot = fileURLToPath(new URL("../../", import.meta.url));
const validator = new Ajv2020({ strict: false, strictNumbers: true });
validator.addSchema(schema, "contracts");

function validate(name: string, value: unknown) {
  return validator.validate({ $ref: `contracts#/$defs/${name}` }, value);
}

describe("authoritative generated contracts", () => {
  it("keeps recursive JSON, exact tuples and non-PASS kinds in the generated types", () => {
    expectTypeOf<RefereeView["agents"][string]>().toEqualTypeOf<JsonValue>();
    expectTypeOf<JsonValue>().not.toBeUnknown();
    expectTypeOf<JsonValue>().not.toBeAny();
    expectTypeOf<OverlayPayload["scores"]>().toEqualTypeOf<
      [number, number, number]
    >();
    expectTypeOf<NonPassMove["kind"]>().toEqualTypeOf<
      Exclude<WireMove["kind"], "pass">
    >();
    expectTypeOf<Extract<Clip, { track: "sfx" }>["payload"]>().toEqualTypeOf<
      Record<string, JsonValue>
    >();
  });
  it("matches actual Pydantic serialization and the real T09 referee projection", () => {
    for (const event of backendEvents)
      expect(validate("Event", event), JSON.stringify(validator.errors)).toBe(
        true,
      );
    expect(
      validate("RefereeView", refereeView),
      JSON.stringify(validator.errors),
    ).toBe(true);
    expect(
      backendEvents.find((event) => event.type === "ToolCalled")?.payload,
    ).toHaveProperty("args.nested");
    const describeEvent = (event: Event) => {
      if (event.type === "ToolCalled") return event.payload.tool;
      return event.game_id;
    };
    expect(backendEvents.map(describeEvent)).toEqual([
      "g_t28_contract",
      "get_observation",
    ]);
    const { type, ...withoutDiscriminator } = backendEvents[0] ?? {};
    expect(type).toBe("GameCreated");
    expect(validate("Event", withoutDiscriminator)).toBe(false);
  });

  it("matches both complete approved overlay timelines, including the zero-duration case", () => {
    expect(overlayExamples).toHaveLength(2);
    expect(overlayPayloads).toHaveLength(9);
    for (const example of overlayExamples) {
      expect(
        validate("Timeline", example),
        JSON.stringify(validator.errors),
      ).toBe(true);
      let end = 0;
      for (const clip of example.clips) {
        expect(clip.start_ms).toBe(end);
        expect(Object.keys(clip.payload)).toHaveLength(8);
        expect(
          validate("OverlayPayload", clip.payload),
          JSON.stringify(validator.errors),
        ).toBe(true);
        end += clip.duration_ms;
      }
      expect(end).toBe(example.duration_ms);
    }
  });

  it("rejects additional overlay fields, missing seats and wrong score tuple lengths", () => {
    const snapshot = overlayPayloads[0];
    if (!snapshot) throw new Error("Missing approved overlay example");
    expect(validate("OverlayPayload", { ...snapshot, history: [] })).toBe(
      false,
    );
    expect(
      validate("OverlayPayload", { ...snapshot, hands: { "0": "", "1": "" } }),
    ).toBe(false);
    expect(validate("OverlayPayload", { ...snapshot, scores: [0, 0] })).toBe(
      false,
    );
    expect(
      validate("OverlayPayload", {
        ...snapshot,
        cards_left: { "0": -1, "1": 0, "2": 0 },
      }),
    ).toBe(false);
  });

  it("preserves track-specific payloads and the conservative recursive JSON sfx type", () => {
    const pause: Clip = {
      id: "e1:pause",
      event_seq: 1,
      track: "pause",
      start_ms: 0,
      duration_ms: 100,
      payload: {},
    };
    const sfx: Clip = {
      ...pause,
      id: "e1:sfx",
      track: "sfx",
      payload: { future: [null, true, { value: 3 }] },
    };
    expect(validate("Clip", pause)).toBe(true);
    expect(validate("Clip", sfx)).toBe(true);
    expect(validate("Clip", { ...pause, payload: { duration_ms: 100 } })).toBe(
      false,
    );
    expect(validate("Clip", { ...pause, track: "camera" })).toBe(false);
  });

  it("consumes the exact override and WebSocket discriminated unions", () => {
    const overrides: OverrideFile = {
      base_rev: 1,
      edits: [{ op: "slowmo", event_seq: 1, rate: 0.5 }],
    };
    const clearCamera: WsMessage = { type: "camera_override", camera: null };
    expect(validate("OverrideFile", overrides)).toBe(true);
    expect(validate("WsMessage", clearCamera)).toBe(true);
    expect(
      validate("OverrideFile", {
        base_rev: 1,
        edits: [{ op: "slowmo", event_seq: 1, rate: 2 }],
      }),
    ).toBe(false);
    expect(
      validate("WsMessage", {
        type: "load",
        game_id: "g_test",
        timeline_rev: 0,
      }),
    ).toBe(false);
    expect(
      validate("WsMessage", {
        type: "camera_override",
        camera: "closeup_1",
        extra: true,
      }),
    ).toBe(false);
    expect(
      validate("WsMessage", {
        type: "playhead",
        game_id: "g_test",
        timeline_rev: 1,
        playing: true,
        t_ms: 0,
        rate: Infinity,
        sent_at: 0,
      }),
    ).toBe(false);
  });

  it("generates twice into a temporary directory with zero diff against committed artifacts", async () => {
    const directory = await mkdtemp(join(tmpdir(), "pkddz-t28-types-"));
    const run = () =>
      execFileSync(
        process.execPath,
        ["scripts/gen-types.mjs", "--out-dir", directory],
        { cwd: webRoot, encoding: "utf8" },
      );
    run();
    const names = ["types.ts", "contract-samples.ts", "contracts.schema.json"];
    const first = await Promise.all(
      names.map((name) => readFile(join(directory, name), "utf8")),
    );
    run();
    const second = await Promise.all(
      names.map((name) => readFile(join(directory, name), "utf8")),
    );
    const committed = await Promise.all(
      names.map((name) => readFile(join(webRoot, "src/shared", name), "utf8")),
    );
    expect(first).toEqual(second);
    expect(second).toEqual(committed);
  }, 30_000);
});
