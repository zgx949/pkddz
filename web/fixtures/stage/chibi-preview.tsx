/** Standalone front-view artwork preview, distinct from the legacy 3D gallery. */
import { createChibiPreview } from "./chibi-preview";
const canvas = document.createElement("canvas");
canvas.style.cssText = "width:100vw;height:100vh;object-fit:contain";
document.body.style.cssText = "margin:0;background:#153b36";
document.body.append(canvas);
Object.assign(window, { chibiPreview: createChibiPreview(canvas) });
