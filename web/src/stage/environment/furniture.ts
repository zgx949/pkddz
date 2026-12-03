/** Original emerald velvet table, champagne rail, pedestal and upholstered seats. */
import { CylinderGeometry } from "three";
import { ToonModel, type Part } from "../characters/toon";
import { SEAT_POSITIONS } from "../characters/placeholder";

function disk(model: ToonModel, part: Part): void {
  const geometry = model.own(new CylinderGeometry(1, 1, 1, 96));
  model.shape(model.root, geometry, part);
}

function table(model: ToonModel): void {
  disk(model, { name: "carved-table-apron", at: [0, 1.05, 0],
    size: [4.1, 0.32, 2.05], color: "#233c36" });
  disk(model, { name: "champagne-rail", at: [0, 1.26, 0],
    size: [4.15, 0.16, 2.1], color: "#d7b674" });
  disk(model, { name: "dark-padded-rail", at: [0, 1.36, 0],
    size: [4.05, 0.14, 2], color: "#224b42" });
  disk(model, { name: "emerald-velvet", at: [0, 1.45, 0],
    size: [3.9, 0.08, 1.82], color: "#16604b" });
  model.ring(model.root, { name: "inlaid-gold-seam", at: [0, 1.5, 0],
    size: [3.7, 1.64, 0.11], color: "#bca46a",
    rotation: [-Math.PI / 2, 0, 0], tube: 0.008 });
  disk(model, { name: "sculpted-pedestal", at: [0, 0.65, 0],
    size: [0.65, 1.1, 0.65], color: "#183b38" });
  disk(model, { name: "pedestal-gold-collar", at: [0, 0.28, 0],
    size: [0.77, 0.16, 0.77], color: "#d7b674" });
  disk(model, { name: "weighted-base", at: [0, 0.12, 0],
    size: [1.4, 0.15, 1], color: "#234b43" });
}

function chair(model: ToonModel, index: number): void {
  const seat = SEAT_POSITIONS[index]!;
  const chair = model.pivot(model.root, `chair-${index}`, [seat[0], 0, seat[2] - 0.8]);
  model.box(chair, { name: "velvet-seat", at: [0, 0.8, -0.08],
    size: [0.68, 0.12, 0.57], color: "#26564c" });
  model.box(chair, { name: "gilded-chairback", at: [0, 1.48, -0.47],
    size: [0.68, 0.77, 0.11], color: "#d7b674" });
  model.box(chair, { name: "tufted-chairback", at: [0, 1.48, -0.34],
    size: [0.59, 0.65, 0.1], color: "#215347" });
  [-1, 1].forEach((side) => {
    model.box(chair, { name: `chair-leg-${side}`, at: [side * 0.47, 0.4, 0],
      size: [0.06, 0.4, 0.37], color: "#b29764" });
  });
}

function deck(model: ToonModel): void {
  [0, 1, 2, 3, 4].forEach((index) => {
    model.box(model.root, { name: `deck-card-${index}`,
      at: [0.85, 1.52 + index * 0.02, 0],
      size: [0.21, 0.012, 0.32], color: "#f3e8ca" });
  });
  model.box(model.root, { name: "deck-back", at: [0.85, 1.625, 0],
    size: [0.18, 0.006, 0.29], color: "#287f88" });
  model.box(model.root, { name: "card-back-diamond", at: [0.85, 1.64, 0],
    size: [0.09, 0.007, 0.09], color: "#e4ca82", rotation: [0, Math.PI / 4, 0] });
}

export function createFurniture(): ToonModel {
  const model = new ToonModel();
  try {
    disk(model, { name: "studio-floor", at: [0, -0.13, 0],
      size: [20, 0.1, 20], color: "#123b35" });
    model.ring(model.root, { name: "floor-inlay", at: [0, -0.06, 0],
      size: [6.5, 6.5, 0.3], color: "#4f7561",
      rotation: [-Math.PI / 2, 0, 0], tube: 0.004 });
    table(model); [0, 1, 2].forEach((index) => chair(model, index)); deck(model);
    return model;
  } catch (error: unknown) { model.dispose(); throw error; }
}
