/** Studio-owned hats and anonymous flying card backs sampled from real anim clips. */
import { Group } from "three";
import type { StageState } from "../../timeline/state";
import { sceneFrame, type SceneFrame } from "../render/frame";
import { SEAT_POSITIONS, type CharacterRig } from "../characters/placeholder";
import { ToonModel } from "../characters/toon";

function hat(model: ToonModel, rig: CharacterRig): Group {
  const root = model.pivot(model.root, "landlord-hat", [0, 0, 0]);
  model.orb(root, { name: "gold-hat-brim", at: [0, 0, 0],
    size: [0.62, 0.08, 0.47], color: "#ffc66a" });
  model.box(root, { name: "orange-hat-crown", at: [0, 0.2, -0.02],
    size: [0.38, 0.25, 0.31], color: "#d98135" });
  model.box(root, { name: "gold-hat-band", at: [0, 0.11, 0.29],
    size: [0.39, 0.055, 0.035], color: "#ffe2a1" });
  const anchor = rig.scene.getObjectByName("hatAnchor");
  const head = anchor ?? rig.scene.getObjectByName("head") ?? rig.scene;
  head.add(root); root.position.set(0, 0.38, 0.27); root.scale.setScalar(0.7);
  if (anchor !== undefined) root.position.set(0, 0, 0);
  if (head === rig.scene) root.position.y = 2.9;
  root.visible = false;
  return root;
}

function flyingCard(model: ToonModel, rig: CharacterRig): Group {
  const root = model.pivot(model.root, "flying-card-back", [0, 0, 0]);
  model.box(root, { name: "anonymous-card", at: [0, 0, 0],
    size: [0.19, 0.28, 0.018], color: "#fff3d9" });
  model.box(root, { name: "anonymous-card-back", at: [0, 0, 0.022],
    size: [0.16, 0.25, 0.008], color: "#267b89" });
  model.box(root, { name: "back-diamond", at: [0, 0, 0.033],
    size: [0.075, 0.075, 0.01], color: "#efd48e",
    rotation: [0, 0, Math.PI / 4] });
  rig.scene.add(root); root.visible = false;
  return root;
}

function sampleCard(card: Group, state: SceneFrame, index: number): void {
  const action = state.characters[index]!;
  card.visible = action.active && action.anim === "play_card" && action.clip !== null;
  const progress = action.progress;
  const seat = SEAT_POSITIONS[index]!;
  card.position.set(0.6 * (1 - progress) - seat[0] * progress,
    1.7 - progress * 0.05 + Math.sin(progress * Math.PI) * 0.65,
    0.45 * (1 - progress) - seat[2] * progress);
  card.rotation.set(-progress * 1.4, progress * 2, -0.3 + progress * 0.6);
}

/** Ownership stays outside CharacterRig.apply and the frozen wire/evaluated state. */
export function createDecorations(rigs: readonly CharacterRig[]) {
  const model = new ToonModel();
  const hats: Group[] = []; const cards: Group[] = [];
  const dispose = () => {
    hats.forEach((item) => item.removeFromParent());
    cards.forEach((item) => item.removeFromParent()); model.dispose();
  };
  try {
    rigs.forEach((rig) => { hats.push(hat(model, rig));
      cards.push(flyingCard(model, rig)); });
  } catch (error: unknown) { dispose(); throw error; }
  return {
    hats, cards,
    apply(input: StageState | SceneFrame, seats: readonly number[]) {
      const state = sceneFrame(input);
      hats.forEach((item, index) => {
        item.visible = seats[index] === state.landlordSeat;
      });
      cards.forEach((card, index) => sampleCard(card, state, seats[index]!));
    },
    dispose,
  };
}
